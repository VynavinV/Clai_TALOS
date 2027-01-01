package main

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"log"
	"sync"
	"time"
)

const pairTimeout = 10 * time.Minute

// state is what the tray shows.
type state struct {
	Text   string `json:"text"`
	Link   string `json:"link"` // a page that needs the user, if any
	Online bool   `json:"online"`
	Paused bool   `json:"paused"`
}

// link keeps this computer connected to TALOS: find it, get approved, then
// fetch and run jobs until the app quits.
type link struct {
	mu       sync.Mutex
	cfg      config
	state    state
	found    []found
	running  map[string]context.CancelFunc
	finished map[string]bool // so that a job sent twice runs once
	changed  chan struct{}   // closed and replaced on every state change
	stop     context.CancelFunc
	retry    chan struct{}
	setupURL string
}

func newLink(cfg config) *link {
	return &link{
		cfg: cfg, running: map[string]context.CancelFunc{}, finished: map[string]bool{},
		changed: make(chan struct{}), retry: make(chan struct{}, 1), state: state{Text: "Starting"},
	}
}

func (l *link) get() (state, <-chan struct{}) {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.state, l.changed
}

func (l *link) set(text, page string, online bool) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.state.Paused {
		return
	}
	next := state{Text: text, Link: page, Online: online}
	if next != l.state {
		l.state = next
		close(l.changed)
		l.changed = make(chan struct{})
	}
}

func (l *link) config() config {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.cfg
}

// use switches to another TALOS, or to a new token for the same one.
func (l *link) use(cfg config) {
	l.mu.Lock()
	l.cfg = cfg
	l.mu.Unlock()
	cfg.save()
}

// restart drops the current connection and begins again right away.
func (l *link) restart() {
	l.mu.Lock()
	if l.stop != nil {
		l.stop()
	}
	l.mu.Unlock()
	select {
	case l.retry <- struct{}{}:
	default:
	}
}

func (l *link) setPaused(paused bool) {
	l.mu.Lock()
	text := "Connecting"
	if paused {
		text = "Paused"
	}
	l.state = state{Text: text, Paused: paused}
	close(l.changed)
	l.changed = make(chan struct{})
	l.mu.Unlock()
	if paused {
		l.stopJobs()
	}
	l.restart()
}

// wait pauses between attempts, or until something asks for another one.
func (l *link) wait(duration time.Duration) {
	select {
	case <-time.After(duration):
	case <-l.retry:
	}
}

const untilAsked = 1000 * time.Hour

func (l *link) run() {
	pause := 2 * time.Second
	for {
		if current, _ := l.get(); current.Paused {
			l.wait(untilAsked)
			continue
		}
		ctx, stop := context.WithCancel(context.Background())
		l.mu.Lock()
		l.stop = stop
		l.mu.Unlock()

		cfg := l.config()
		began := time.Now()
		var err error
		switch {
		case cfg.Server == "":
			err = l.findServer()
		case cfg.Token == "":
			err = l.pair(ctx)
		default:
			err = l.work(ctx)
		}
		interrupted := ctx.Err() != nil
		stop()

		switch {
		case err == nil || interrupted:
			pause = 2 * time.Second
		case errors.Is(err, errNeedsUser):
			l.wait(untilAsked)
		default:
			log.Print("not connected: ", err)
			if time.Since(began) > time.Minute {
				pause = 2 * time.Second // it worked for a while, so try again soon
			}
			l.set("Can't reach Clai. Is Tailscale on?", "", false)
			l.wait(pause)
			pause = min(pause*2, 30*time.Second)
		}
	}
}

var errNeedsUser = errors.New("waiting for the user")

// findServer looks for TALOS on the user's own Tailscale devices. If that
// doesn't settle it, a page on this computer asks.
func (l *link) findServer() error {
	l.set("Looking for Clai", "", false)
	list, err := findTalos()
	if err == nil && len(list) == 1 {
		log.Print("found TALOS at ", list[0].Address)
		l.use(config{Server: list[0].Address})
		return nil
	}
	l.mu.Lock()
	l.found = list
	page := l.setupURL
	l.mu.Unlock()
	text := "Choose where Clai is"
	if err != nil {
		text = "Tailscale is not running"
	} else if len(list) == 0 {
		text = "Clai was not found"
	}
	l.set(text, page, false)
	openPage(page)
	return errNeedsUser
}

// pair shows the user a page on their dashboard where they allow this
// computer, and waits for that.
func (l *link) pair(ctx context.Context) error {
	cfg := l.config()
	cfg.Token = newToken()
	talos := newClient(cfg)
	page, err := talos.askToPair(ctx)
	if err != nil {
		return err
	}
	l.set("Waiting for you to click Allow", page, false)
	openPage(page)
	for deadline := time.Now().Add(pairTimeout); time.Now().Before(deadline); {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(2 * time.Second):
		}
		approved, err := talos.pairApproved(ctx)
		if approved {
			log.Print("connected to ", cfg.Server)
			l.use(cfg)
			go askForFolders()
			return nil
		}
		if errors.Is(err, errExpired) {
			break
		}
	}
	l.set("Not connected", "", false)
	return errNeedsUser
}

// work fetches jobs until the connection fails.
func (l *link) work(ctx context.Context) error {
	cfg := l.config()
	talos := newClient(cfg)
	online := false
	for {
		// The first poll returns at once, which shows that the connection works.
		orders, err := talos.poll(ctx, l.runningIDs(), online)
		if errors.Is(err, errNotConnected) {
			log.Print("this computer was removed from Clai")
			l.stopJobs()
			l.use(config{Server: cfg.Server})
			l.set("Removed from Clai", "", false)
			return errNeedsUser
		}
		if err != nil {
			return err
		}
		online = true
		l.set("Connected to Clai", "", true)
		for _, id := range orders.Cancel {
			l.cancelJob(id)
		}
		for _, job := range orders.Jobs {
			l.startJob(talos, job)
		}
	}
}

func (l *link) runningIDs() []string {
	l.mu.Lock()
	defer l.mu.Unlock()
	ids := []string{}
	for id := range l.running {
		ids = append(ids, id)
	}
	return ids
}

func (l *link) startJob(talos *client, job job) {
	ctx, cancel := context.WithCancel(context.Background())
	l.mu.Lock()
	known := l.running[job.ID] != nil || l.finished[job.ID]
	if !known {
		l.running[job.ID] = cancel
	}
	l.mu.Unlock()
	if known {
		cancel()
		return
	}
	go func() {
		defer cancel()
		log.Print(job.summary())
		result := job.do(ctx)
		// It counts as running until TALOS has the result.
		for try := time.Second; ctx.Err() == nil; try = min(try*2, 30*time.Second) {
			err := talos.sendResult(ctx, job.ID, result)
			if err == nil || errors.Is(err, errNotConnected) {
				break
			}
			log.Print("could not send a result: ", err)
			select {
			case <-ctx.Done():
			case <-time.After(try):
			}
		}
		l.mu.Lock()
		delete(l.running, job.ID)
		l.finished[job.ID] = true
		l.mu.Unlock()
	}()
}

func (l *link) cancelJob(id string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if cancel := l.running[id]; cancel != nil {
		cancel()
	}
}

func (l *link) stopJobs() {
	for _, id := range l.runningIDs() {
		l.cancelJob(id)
	}
	for deadline := time.Now().Add(3 * time.Second); len(l.runningIDs()) > 0 && time.Now().Before(deadline); {
		time.Sleep(20 * time.Millisecond)
	}
}

func newToken() string {
	raw := make([]byte, 32)
	_, _ = rand.Read(raw) // never fails: Go ends the program instead
	return base64.RawURLEncoding.EncodeToString(raw)
}

func openPage(address string) {
	if err := openTarget(address); err != nil {
		log.Printf("could not open %s: %v", address, err)
	}
}
