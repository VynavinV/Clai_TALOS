package main

import (
	"bufio"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

const unitName = "clai-companion.service"

func tailscalePaths() []string {
	return []string{"tailscale", "/usr/bin/tailscale", "/usr/local/bin/tailscale"}
}

func computerName() string {
	name, _ := os.Hostname()
	return name
}

func userName() string { return os.Getenv("USER") }

func askForFolders() {}

func showProblem(text string) {
	_ = exec.Command("notify-send", appName, text).Run()
}

// sessionEnvironment says how to reach the user's screen. The app can start
// before they log in to the desktop, so this is asked for when it is needed.
func sessionEnvironment() []string {
	out, err := exec.Command("systemctl", "--user", "show-environment").Output()
	if err != nil {
		return nil // no systemd: the app was started from the desktop itself
	}
	env := []string{}
	for _, line := range strings.Split(string(out), "\n") {
		key, value, _ := strings.Cut(line, "=")
		switch key {
		case "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS",
			"XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_RUNTIME_DIR", "XDG_DATA_DIRS":
			if !strings.HasPrefix(value, "$'") { // quoted: not one of the plain values expected here
				env = append(env, key+"="+value)
			}
		}
	}
	return env
}

func desktopCommand(name string, args ...string) *exec.Cmd {
	cmd := exec.Command(name, args...)
	cmd.Env = append(os.Environ(), sessionEnvironment()...)
	return cmd
}

var errNoDesktop = errors.New("nobody is logged in to a desktop on this computer, so nothing can be opened")

func hasDesktop() bool {
	for _, entry := range append(os.Environ(), sessionEnvironment()...) {
		if strings.HasPrefix(entry, "DISPLAY=") || strings.HasPrefix(entry, "WAYLAND_DISPLAY=") {
			return true
		}
	}
	return false
}

func openTarget(target string) error {
	if !hasDesktop() {
		return errNoDesktop
	}
	return quickly(desktopCommand("xdg-open", target))
}

func openApp(app, target string) error {
	if !hasDesktop() {
		return errNoDesktop
	}
	args := []string{}
	if target != "" {
		args = append(args, target)
	}
	if entry := findDesktopEntry(app); entry != "" {
		if _, err := exec.LookPath("gtk-launch"); err == nil {
			return quickly(desktopCommand("gtk-launch", append([]string{strings.TrimSuffix(filepath.Base(entry), ".desktop")}, args...)...))
		}
		return quickly(desktopCommand("gio", append([]string{"launch", entry}, args...)...))
	}
	path, err := exec.LookPath(app)
	if err != nil {
		return fmt.Errorf("there is no app called %q", app)
	}
	return quickly(desktopCommand(path, args...))
}

// findDesktopEntry looks an app up by the name shown in menus. An exact match
// wins over a partial one: "Code" is not "Code::Blocks".
func findDesktopEntry(app string) string {
	folders := []string{}
	home, _ := os.UserHomeDir()
	folders = append(folders, filepath.Join(home, ".local/share/applications"), filepath.Join(home, ".local/share/flatpak/exports/share/applications"))
	folders = append(folders, "/usr/local/share/applications", "/usr/share/applications",
		"/var/lib/flatpak/exports/share/applications", "/var/lib/snapd/desktop/applications")
	app = strings.ToLower(app)
	partial := ""
	for _, folder := range folders {
		entries, _ := filepath.Glob(filepath.Join(folder, "*.desktop"))
		for _, entry := range entries {
			id := strings.ToLower(strings.TrimSuffix(filepath.Base(entry), ".desktop"))
			name := strings.ToLower(desktopName(entry))
			if name == app || id == app {
				return entry
			}
			if partial == "" && strings.Contains(name, app) {
				partial = entry
			}
		}
	}
	return partial
}

func desktopName(path string) string {
	file, err := os.Open(path)
	if err != nil {
		return ""
	}
	defer file.Close()
	for lines := bufio.NewScanner(file); lines.Scan(); {
		if name, ok := strings.CutPrefix(lines.Text(), "Name="); ok {
			return name
		}
	}
	return ""
}

// ---------------------------------------------------------------------------
// Installing
// ---------------------------------------------------------------------------

func homePath(parts ...string) string {
	home, _ := os.UserHomeDir()
	return filepath.Join(append([]string{home}, parts...)...)
}

func installedBinary() string { return homePath(".local", "bin", "clai-companion") }
func unitFile() string        { return homePath(".config", "systemd", "user", unitName) }
func autostartFile() string   { return homePath(".config", "autostart", "clai-companion.desktop") }

func isInstalled() bool {
	self, err := os.Executable()
	if err != nil {
		return false
	}
	self, _ = filepath.EvalSymlinks(self)
	target, _ := filepath.EvalSymlinks(installedBinary())
	return self == target
}

func installFiles() error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	_ = exec.Command("systemctl", "--user", "stop", unitName).Run()
	if err := copyProgram(self, installedBinary()); err != nil {
		return err
	}
	if exec.Command("systemctl", "--user", "show-environment").Run() != nil {
		return installAutostart()
	}
	unit := `[Unit]
Description=Clai Companion

[Service]
ExecStart=%h/.local/bin/clai-companion
Restart=on-failure
RestartSec=5
# Programs Clai started for the user outlive the app.
KillMode=process

[Install]
WantedBy=default.target
`
	if err := writeFile(unitFile(), unit); err != nil {
		return err
	}
	for _, args := range [][]string{{"daemon-reload"}, {"enable", unitName}, {"restart", unitName}} {
		if out, err := exec.Command("systemctl", append([]string{"--user"}, args...)...).CombinedOutput(); err != nil {
			return fmt.Errorf("systemctl --user %s: %s", strings.Join(args, " "), strings.TrimSpace(string(out)))
		}
	}
	if !hasDesktop() {
		// A server: keep the app running when nobody is logged in.
		_ = exec.Command("loginctl", "--no-ask-password", "enable-linger").Run()
	}
	return nil
}

// installAutostart is for desktops without systemd.
func installAutostart() error {
	entry := "[Desktop Entry]\nType=Application\nName=" + appName + "\nExec=\"" + installedBinary() + "\"\nTerminal=false\n"
	if err := writeFile(autostartFile(), entry); err != nil {
		return err
	}
	cmd := exec.Command(installedBinary())
	newProcessGroup(cmd)
	return cmd.Start()
}

func copyProgram(from, to string) error {
	source, err := os.Open(from)
	if err != nil {
		return err
	}
	defer source.Close()
	if err := os.MkdirAll(filepath.Dir(to), 0o755); err != nil {
		return err
	}
	// A program that is running can be replaced but not overwritten.
	temp, err := os.CreateTemp(filepath.Dir(to), ".clai-companion-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	_, err = io.Copy(temp, source)
	if err = errors.Join(err, temp.Chmod(0o755), temp.Close()); err != nil {
		return err
	}
	return os.Rename(temp.Name(), to)
}

func writeFile(path, text string) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return os.WriteFile(path, []byte(text), 0o644)
}

func uninstallFiles() {
	_ = exec.Command("systemctl", "--user", "disable", unitName).Run()
	for _, path := range []string{unitFile(), autostartFile(), installedBinary()} {
		_ = os.Remove(path)
	}
	_ = exec.Command("systemctl", "--user", "daemon-reload").Run()
}
