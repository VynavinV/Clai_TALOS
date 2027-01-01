// Clai Companion runs in the background and lets Clai use this computer.
//
// It connects out to TALOS over Tailscale, waits for work and does it as the
// logged-in user. It opens no ports to the network and needs no admin rights.
// The server side is src/companion_api.py.
package main

import (
	"flag"
	"fmt"
	"os"
	"time"
)

// Same number as VERSION in src/companion_api.py. Raising both on master
// publishes a release.
const version = "0.1.0"

const appName = "Clai Companion"

func main() {
	server := flag.String("server", "", "address of your TALOS dashboard")
	remove := flag.Bool("uninstall", false, "remove the app from this computer")
	showVersion := flag.Bool("version", false, "print the version")
	portable := flag.Bool("no-install", false, "run from here without installing")
	printEnv := flag.Bool("print-env", false, "internal: report the environment of a login shell")
	flag.Parse()

	switch {
	case *showVersion:
		fmt.Println(version)
	case *printEnv:
		printEnvironment()
	case *remove:
		uninstall()
	case *portable || isInstalled():
		run(*server)
	default:
		if err := install(*server); err != nil {
			fmt.Fprintln(os.Stderr, "[fail]", err)
			showProblem("Clai Companion could not be installed: " + err.Error())
			os.Exit(1)
		}
	}
}

// run is the app itself. It returns when the user quits.
func run(server string) {
	if old := findRunning(); old != nil {
		// Opened a second time: show the first one's page and leave it be.
		old.ask("open")
		return
	}
	openActivityLog()
	cfg := loadConfig()
	if server != "" && cfg.Server != server {
		cfg = config{Server: server}
		cfg.save()
	}
	link := newLink(cfg)
	stopLocal := serveLocal(link)
	defer stopLocal()
	go link.run()
	runTray(link) // blocks until quit
	link.stopJobs()
}

// install copies the app into place, starts it there and at every login.
func install(server string) error {
	if old := findRunning(); old != nil {
		old.ask("quit")
		old.waitGone(10 * time.Second)
	}
	if server != "" {
		if cfg := loadConfig(); cfg.Server != server {
			config{Server: server}.save()
		}
	}
	if err := installFiles(); err != nil {
		return err
	}
	if !hasTerminal() {
		return nil
	}
	fmt.Println("[ok] Installed. It starts by itself when you log in.")
	followSetup()
	return nil
}

// followSetup tells someone at a terminal what to click, which is the only
// way to finish on a computer without a screen.
func followSetup() {
	shown := ""
	for deadline := time.Now().Add(pairTimeout); time.Now().Before(deadline); time.Sleep(500 * time.Millisecond) {
		app := findRunning()
		if app == nil {
			continue
		}
		state, err := app.status()
		if err != nil {
			continue
		}
		if state.Online {
			fmt.Println("[ok] Connected. Clai can use this computer now.")
			return
		}
		line := state.Text
		if state.Link != "" {
			line += ": " + state.Link
		}
		if line != shown && state.Text != "" {
			fmt.Println("[..]", line)
			shown = line
		}
	}
}

// uninstall removes every trace of the app, here and in TALOS.
func uninstall() {
	if old := findRunning(); old != nil {
		old.ask("quit")
		old.waitGone(10 * time.Second)
	}
	if cfg := loadConfig(); cfg.Token != "" {
		_ = newClient(cfg).leave()
	}
	_ = os.RemoveAll(configDir())
	uninstallFiles()
	fmt.Println("[ok] Removed.")
}

func hasTerminal() bool {
	info, err := os.Stdout.Stat()
	return err == nil && info.Mode()&os.ModeCharDevice != 0
}
