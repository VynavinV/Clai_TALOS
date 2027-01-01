package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"
)

// useTempHome keeps a test's settings away from the real ones.
func useTempHome(t *testing.T) {
	home := t.TempDir()
	for _, name := range []string{"HOME", "APPDATA", "LOCALAPPDATA", "USERPROFILE"} {
		t.Setenv(name, home)
	}
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, "config"))
}

// fakeTalos answers like src/companion_api.py.
type fakeTalos struct {
	mu      sync.Mutex
	token   string
	removed bool
	jobs    []job
	cancel  []string
	results chan map[string]any
}

func (f *fakeTalos) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	var body map[string]any
	_ = json.NewDecoder(r.Body).Decode(&body)
	reply := any(map[string]any{"ok": true})
	known := f.token != "" && r.Header.Get("Authorization") == "Bearer "+f.token && !f.removed
	switch path := strings.TrimPrefix(r.URL.Path, "/api/companion/"); {
	case path == "hello":
		reply = map[string]any{"talos": true, "name": "Clai"}
	case path == "pair" && r.Method == "POST":
		f.token = strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		reply = map[string]any{"url": "/companion?code=abc"}
	case path == "pair":
		reply = map[string]any{"status": "approved"}
	case !known:
		w.WriteHeader(http.StatusUnauthorized)
		return
	case path == "jobs":
		reply = orders{Jobs: f.jobs, Cancel: f.cancel}
		time.Sleep(10 * time.Millisecond)
	case path == "result":
		f.results <- body
	}
	_ = json.NewEncoder(w).Encode(reply)
}

func (f *fakeTalos) change(do func()) {
	f.mu.Lock()
	defer f.mu.Unlock()
	do()
}

func startFake(t *testing.T) (*fakeTalos, string) {
	talos := &fakeTalos{results: make(chan map[string]any, 10)}
	server := httptest.NewServer(talos)
	t.Cleanup(server.Close)
	return talos, server.URL
}

func waitFor(t *testing.T, what string, done func() bool) {
	t.Helper()
	for deadline := time.Now().Add(15 * time.Second); time.Now().Before(deadline); time.Sleep(10 * time.Millisecond) {
		if done() {
			return
		}
	}
	t.Fatal("never happened: ", what)
}

func takeResult(t *testing.T, talos *fakeTalos) map[string]any {
	t.Helper()
	select {
	case body := <-talos.results:
		return body["result"].(map[string]any)
	case <-time.After(20 * time.Second):
		t.Fatal("no result")
		return nil
	}
}

func TestWorkRunsEachJobOnceAndStopsOnRequest(t *testing.T) {
	useTempHome(t)
	talos, address := startFake(t)
	talos.token = newToken()
	l := newLink(config{Server: address, Token: talos.token})
	go l.run()
	waitFor(t, "connected", func() bool { s, _ := l.get(); return s.Online })

	// Offered again and again, like when an answer was lost.
	talos.change(func() { talos.jobs = []job{{ID: "a", Action: "write", Args: jobArgs{Path: "x.txt", Content: "hi"}}} })
	if result := takeResult(t, talos); result["status"] != "written" {
		t.Error(result)
	}
	time.Sleep(200 * time.Millisecond)
	if len(talos.results) != 0 {
		t.Error("a job ran twice")
	}

	talos.change(func() {
		talos.jobs = []job{{ID: "b", Action: "run", Args: jobArgs{Command: pick("sleep 60", "Start-Sleep 60"), TimeoutS: 90}}}
	})
	waitFor(t, "running", func() bool { return len(l.runningIDs()) == 1 })
	talos.change(func() { talos.jobs, talos.cancel = nil, []string{"b"} })
	waitFor(t, "stopped", func() bool { return len(l.runningIDs()) == 0 })

	talos.change(func() { talos.removed = true })
	waitFor(t, "removed", func() bool { return l.config().Token == "" })
	if s, _ := l.get(); s.Online {
		t.Error("still shown as connected")
	}
	if saved := loadConfig(); saved.Token != "" || saved.Server != address {
		t.Errorf("saved %+v", saved)
	}
}

func TestPausingStopsEverything(t *testing.T) {
	useTempHome(t)
	talos, address := startFake(t)
	talos.token = newToken()
	l := newLink(config{Server: address, Token: talos.token})
	go l.run()
	waitFor(t, "connected", func() bool { s, _ := l.get(); return s.Online })
	l.setPaused(true)
	time.Sleep(100 * time.Millisecond)
	talos.change(func() { talos.jobs = []job{{ID: "c", Action: "read", Args: jobArgs{Path: "x"}}} })
	time.Sleep(300 * time.Millisecond)
	if s, _ := l.get(); len(talos.results) != 0 || s.Online || !s.Paused {
		t.Errorf("worked while paused: %+v", s)
	}
	l.setPaused(false)
	takeResult(t, talos)
}

func TestOnlyTheUsersOwnComputersAreAsked(t *testing.T) {
	status := tailscaleStatus{
		Self: node{DNSName: "mac.example.ts.net.", UserID: 1, OS: "macOS", Online: true},
		Peer: map[string]node{
			"a": {DNSName: "server.example.ts.net.", UserID: 1, OS: "linux", Online: true},
			"b": {DNSName: "friend.example.ts.net.", UserID: 2, OS: "linux", Online: true},
			"c": {DNSName: "phone.example.ts.net.", UserID: 1, OS: "android", Online: true},
			"d": {DNSName: "old.example.ts.net.", UserID: 1, OS: "linux"},
		},
	}
	want := []string{
		"https://server.example.ts.net", "http://server.example.ts.net:8080",
		"https://mac.example.ts.net", "http://mac.example.ts.net:8080",
	}
	if got := candidates(status); !reflect.DeepEqual(got, want) {
		t.Errorf("%q", got)
	}
}

func TestProbeFindsTalosAndNothingElse(t *testing.T) {
	_, address := startFake(t)
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { _, _ = w.Write([]byte("{}")) }))
	defer other.Close()
	// Both have the same host here, so ask them separately.
	if got := probe([]string{address}); len(got) != 1 || got[0].Name != "Clai" {
		t.Errorf("%v", got)
	}
	if got := probe([]string{other.URL, "http://127.0.0.1:1"}); len(got) != 0 {
		t.Errorf("%v", got)
	}
}

func TestAddresses(t *testing.T) {
	for given, want := range map[string]string{
		" clai.example.ts.net ":             "https://clai.example.ts.net",
		"https://clai.example.ts.net/login": "https://clai.example.ts.net",
		"http://127.0.0.1:8080/":            "http://127.0.0.1:8080",
		"http://100.64.1.2:8080":            "http://100.64.1.2:8080",
		"http://192.168.1.5:8080":           "",
		"http://8.8.8.8":                    "",
		"ftp://clai.example.ts.net":         "",
		"https://user:pw@example.com":       "",
		"":                                  "",
	} {
		got, err := cleanAddress(given)
		if got != want || (err == nil) != (want != "") {
			t.Errorf("%q became %q, %v", given, got, err)
		}
	}
}

func TestTheSetupPageAndASecondCopy(t *testing.T) {
	useTempHome(t)
	_, address := startFake(t)
	l := newLink(config{})
	l.set("Tailscale is not running", "", false)
	stop := serveLocal(l)
	defer stop()

	app := findRunning()
	if app == nil {
		t.Fatal("a second copy can't find the first")
	}
	page := func(form string) string {
		res, err := http.Post(app.URL, "application/x-www-form-urlencoded", strings.NewReader(form))
		if err != nil {
			t.Fatal(err)
		}
		defer res.Body.Close()
		text, _ := io.ReadAll(res.Body)
		return string(text)
	}
	if text := page("address=http://127.0.0.1:1"); !strings.Contains(text, "did not answer") {
		t.Error(text)
	}
	if text := page("address=" + address); !strings.Contains(text, "Almost done") || l.config().Server != address {
		t.Error(text)
	}
	if res, err := http.Get("http://" + strings.Split(app.URL, "/")[2] + "/"); err != nil || res.StatusCode != http.StatusNotFound {
		t.Error("the page opens without its secret")
	}
}
