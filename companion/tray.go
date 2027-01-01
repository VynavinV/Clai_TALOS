package main

import (
	_ "embed"
	"os"
	"os/signal"
	"runtime"
	"sync"
	"syscall"

	"fyne.io/systray"
)

//go:embed icons/tray.png
var trayPNG []byte

//go:embed icons/tray.ico
var trayICO []byte

//go:embed icons/tray-linux.png
var trayLinuxPNG []byte

var (
	quit     = make(chan struct{})
	quitOnce sync.Once
)

// quitTray makes runTray return.
func quitTray() { quitOnce.Do(func() { close(quit) }) }

// runTray shows the icon until the user quits. On a computer without a place
// for one, the app works all the same.
func runTray(l *link) {
	signals := make(chan os.Signal, 1)
	signal.Notify(signals, os.Interrupt, syscall.SIGTERM)
	go func() {
		<-signals
		quitTray()
	}()
	if !trayPossible() {
		<-quit
		return
	}
	go func() {
		<-quit
		systray.Quit()
	}()
	systray.Run(func() { buildTray(l) }, nil)
}

// trayPossible is false on Linux without a session bus, which the icon needs.
func trayPossible() bool {
	return runtime.GOOS != "linux" || os.Getenv("DBUS_SESSION_BUS_ADDRESS") != ""
}

func buildTray(l *link) {
	switch runtime.GOOS {
	case "darwin":
		systray.SetTemplateIcon(trayPNG, trayPNG) // black or white, to suit the menu bar
	case "windows":
		systray.SetIcon(trayICO)
	default:
		systray.SetIcon(trayLinuxPNG)
	}
	systray.SetTooltip(appName)

	status := systray.AddMenuItem("Starting", "")
	status.Disable()
	systray.AddSeparator()
	dashboard := systray.AddMenuItem("Open Dashboard", "")
	activity := systray.AddMenuItem("Show What Clai Did", "")
	pause := systray.AddMenuItem("Pause", "Stop Clai from using this computer")
	systray.AddSeparator()
	remove := systray.AddMenuItem("Remove from This Computer", "")
	confirm := remove.AddSubMenuItem("Yes, Remove It", "")
	leave := systray.AddMenuItem("Quit", "")

	go func() {
		for {
			current, changed := l.get()
			status.SetTitle(current.Text)
			if current.Paused {
				pause.SetTitle("Resume")
			} else {
				pause.SetTitle("Pause")
			}
			switch {
			case current.Link != "":
				dashboard.SetTitle("Finish Setup")
			case l.config().Token == "":
				dashboard.SetTitle("Connect")
			default:
				dashboard.SetTitle("Open Dashboard")
			}
			<-changed
		}
	}()
	go func() {
		for {
			select {
			case <-dashboard.ClickedCh:
				go l.openDashboard()
			case <-activity.ClickedCh:
				go openPage(configFile("activity.log"))
			case <-pause.ClickedCh:
				current, _ := l.get()
				go l.setPaused(!current.Paused)
			case <-confirm.ClickedCh:
				go func() {
					l.setPaused(true)
					if cfg := l.config(); cfg.Token != "" {
						_ = newClient(cfg).leave()
					}
					_ = os.RemoveAll(configDir())
					uninstallFiles()
					quitTray()
				}()
			case <-leave.ClickedCh:
				quitTray()
			}
		}
	}()
}
