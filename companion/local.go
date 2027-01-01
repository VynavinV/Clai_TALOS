package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"html/template"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"time"
)

// The app answers on this computer only, at an address with a secret in it:
// for the setup page, and so that a second copy can find the first.

type running struct {
	URL string `json:"url"`
}

var localClient = &http.Client{Timeout: 2 * time.Second}

// findRunning returns the copy of the app that is running now, if any.
func findRunning() *running {
	var app running
	data, err := os.ReadFile(configFile("running.json"))
	if err != nil || json.Unmarshal(data, &app) != nil {
		return nil
	}
	if _, err := app.status(); err != nil {
		return nil
	}
	return &app
}

func (r *running) status() (state, error) {
	var current state
	res, err := localClient.Get(r.URL + "status")
	if err != nil {
		return current, err
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return current, errors.New(res.Status)
	}
	return current, json.NewDecoder(res.Body).Decode(&current)
}

func (r *running) ask(what string) {
	if res, err := localClient.Post(r.URL+what, "text/plain", nil); err == nil {
		res.Body.Close()
	}
}

func (r *running) waitGone(limit time.Duration) {
	for deadline := time.Now().Add(limit); time.Now().Before(deadline); time.Sleep(100 * time.Millisecond) {
		if _, err := r.status(); err != nil {
			return
		}
	}
}

func serveLocal(l *link) (stop func()) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		log.Print("no setup page: ", err)
		return func() {}
	}
	base := "/" + newToken() + "/"
	address := fmt.Sprintf("http://%s%s", listener.Addr(), base)
	l.setupURL = address

	pages := http.NewServeMux()
	pages.HandleFunc("GET "+base+"{$}", func(w http.ResponseWriter, _ *http.Request) { l.showSetup(w, "") })
	pages.HandleFunc("POST "+base+"{$}", l.submitSetup)
	pages.HandleFunc("GET "+base+"status", func(w http.ResponseWriter, _ *http.Request) {
		current, _ := l.get()
		_ = json.NewEncoder(w).Encode(current)
	})
	pages.HandleFunc("POST "+base+"open", func(http.ResponseWriter, *http.Request) { go l.openDashboard() })
	pages.HandleFunc("POST "+base+"quit", func(http.ResponseWriter, *http.Request) { go quitTray() })

	writeJSON("running.json", running{URL: address})
	server := &http.Server{Handler: pages, ReadHeaderTimeout: 5 * time.Second}
	go func() { _ = server.Serve(listener) }()
	return func() {
		_ = server.Close()
		_ = os.Remove(configFile("running.json"))
	}
}

// openDashboard shows whatever needs the user now, or else the dashboard.
func (l *link) openDashboard() {
	current, _ := l.get()
	switch cfg := l.config(); {
	case current.Link != "":
		openPage(current.Link)
	case cfg.Token != "":
		openPage(cfg.Server + "/companion")
	default:
		l.restart()
	}
}

var setupPage = template.Must(template.New("setup").Parse(`<!DOCTYPE html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Clai Companion</title>
<style>
  body { font: 16px/1.5 -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0a0a0f; color: #e0e0e0; margin: 0; display: grid; place-items: center; min-height: 100vh; }
  main { width: min(26rem, calc(100vw - 2rem)); }
  h1 { font-size: 1.4rem; color: #fff; margin: 0 0 .5rem; }
  p { color: #9a9aa5; margin: 0 0 1.25rem; }
  form { margin: 0 0 .75rem; }
  label { display: block; font-size: .9rem; margin-bottom: .4rem; }
  input { box-sizing: border-box; width: 100%; padding: .7rem .9rem; font: inherit; color: #fff; background: #16161f; border: 1px solid #33333f; border-radius: 8px; margin-bottom: .75rem; }
  button { width: 100%; padding: .7rem; font: inherit; font-weight: 500; color: #63b3ed; background: #14212d; border: 1px solid #2c4a63; border-radius: 8px; cursor: pointer; }
  button:hover { background: #1b2e3f; }
  .quiet { background: none; border-color: #33333f; color: #bbb; }
  .problem { color: #f56565; }
</style>
<main>
{{if .Done}}
  <h1>Almost done</h1>
  <p>Your dashboard opens next. Click Allow there. You can close this page.</p>
{{else}}
  <h1>{{if .Found}}Which one is yours?{{else}}Where is Clai?{{end}}</h1>
  <p>{{if .Found}}TALOS is running on more than one of your computers.{{else if .Tailscale}}TALOS was not found on your Tailscale devices. Check that it is running, or enter its address.{{else}}Tailscale is not running on this computer. Turn it on, sign in, then search again.{{end}}</p>
  {{if .Problem}}<p class="problem" role="alert">{{.Problem}}</p>{{end}}
  {{range .Found}}<form method="post"><input type="hidden" name="address" value="{{.Address}}"><button>{{.Name}} at {{.Address}}</button></form>{{end}}
  <form method="post"><button class="{{if .Found}}quiet{{end}}" name="again" value="1">Search again</button></form>
  <form method="post">
    <label for="address">Address of your dashboard</label>
    <input id="address" name="address" placeholder="https://my-server.tailnet.ts.net" autocomplete="off" spellcheck="false">
    <button class="quiet">Connect</button>
  </form>
{{end}}
</main>
</html>`))

func (l *link) showSetup(w io.Writer, problem string) {
	l.mu.Lock()
	done, list, text := l.cfg.Server != "", l.found, l.state.Text
	l.mu.Unlock()
	err := setupPage.Execute(w, map[string]any{
		"Done": done, "Found": list, "Problem": problem, "Tailscale": text != "Tailscale is not running",
	})
	if err != nil {
		log.Print("setup page: ", err)
	}
}

func (l *link) submitSetup(w http.ResponseWriter, r *http.Request) {
	if l.config().Server == "" && r.FormValue("again") == "" {
		address, err := cleanAddress(r.FormValue("address"))
		if err == nil {
			if _, err = newClient(config{Server: address}).hello(r.Context()); err != nil {
				err = fmt.Errorf("TALOS did not answer at %s. Update TALOS if it is older than this app.", address)
			}
		}
		if err != nil {
			l.showSetup(w, err.Error())
			return
		}
		l.use(config{Server: address})
	}
	if r.FormValue("again") != "" {
		list, err := findTalos()
		l.mu.Lock()
		l.found = list
		if err == nil && l.state.Text == "Tailscale is not running" {
			l.state.Text = "Clai was not found"
		}
		if len(list) == 1 && l.cfg.Server == "" {
			l.cfg = config{Server: list[0].Address}
			l.cfg.save()
		}
		l.mu.Unlock()
		if l.config().Server == "" {
			l.showSetup(w, "")
			return
		}
	}
	l.restart()
	l.showSetup(w, "")
}
