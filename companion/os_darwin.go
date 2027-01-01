package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const launchLabel = "com.vynavin.clai-companion"

func tailscalePaths() []string {
	return []string{
		"/Applications/Tailscale.app/Contents/MacOS/Tailscale",
		"/opt/homebrew/bin/tailscale", "/usr/local/bin/tailscale",
	}
}

func computerName() string {
	if out, err := exec.Command("/usr/sbin/scutil", "--get", "ComputerName").Output(); err == nil {
		return strings.TrimSpace(string(out))
	}
	name, _ := os.Hostname()
	return strings.TrimSuffix(name, ".local")
}

func userName() string { return os.Getenv("USER") }

func sessionEnvironment() []string { return nil }

func openTarget(target string) error { return quickly(exec.Command("/usr/bin/open", target)) }

func openApp(app, target string) error {
	args := []string{"-a", app}
	if target != "" {
		args = append(args, target)
	}
	return quickly(exec.Command("/usr/bin/open", args...))
}

// askForFolders makes macOS show its permission prompts right after setup,
// while the user is there, instead of during the first task.
func askForFolders() {
	home, err := os.UserHomeDir()
	if err != nil {
		return
	}
	for _, name := range []string{"Desktop", "Documents", "Downloads"} {
		_, _ = os.ReadDir(filepath.Join(home, name))
	}
}

func showProblem(text string) {
	script := "on run argv\ndisplay alert \"" + appName + "\" message (item 1 of argv)\nend run"
	_ = exec.Command("/usr/bin/osascript", "-e", script, text).Run()
}

// ---------------------------------------------------------------------------
// Installing
// ---------------------------------------------------------------------------

func homePath(parts ...string) string {
	home, _ := os.UserHomeDir()
	return filepath.Join(append([]string{home}, parts...)...)
}

func installedApp() string { return homePath("Applications", appName+".app") }
func launchAgent() string {
	return homePath("Library", "LaunchAgents", launchLabel+".plist")
}

// currentApp is the .app this program runs from, or "" for a bare binary.
func currentApp() string {
	self, err := os.Executable()
	if err != nil {
		return ""
	}
	if self, err = filepath.EvalSymlinks(self); err != nil {
		return ""
	}
	app := filepath.Dir(filepath.Dir(filepath.Dir(self)))
	if !strings.HasSuffix(app, ".app") {
		return ""
	}
	return app
}

func isInstalled() bool { return currentApp() == installedApp() }

func launchDomain() string {
	account, err := user.Current()
	if err != nil {
		return "gui/" + strconv.Itoa(os.Getuid())
	}
	return "gui/" + account.Uid
}

func installFiles() error {
	from := currentApp()
	if from == "" {
		return errors.New("run the app from its .app, or pass --no-install")
	}
	_ = exec.Command("/bin/launchctl", "bootout", launchDomain()+"/"+launchLabel).Run()
	if err := os.MkdirAll(filepath.Dir(installedApp()), 0o755); err != nil {
		return err
	}
	if err := os.RemoveAll(installedApp()); err != nil {
		return err
	}
	if out, err := exec.Command("/usr/bin/ditto", from, installedApp()).CombinedOutput(); err != nil {
		return fmt.Errorf("copying the app failed: %s", out)
	}
	// The user already chose to open this app; don't make macOS ask again.
	_ = exec.Command("/usr/bin/xattr", "-dr", "com.apple.quarantine", installedApp()).Run()

	plist := fmt.Sprintf(`<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>%s</string>
  <key>AssociatedBundleIdentifiers</key><string>%s</string>
  <key>ProgramArguments</key><array><string>%s</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ProcessType</key><string>Interactive</string>
</dict>
</plist>
`, launchLabel, launchLabel, xmlEscape(filepath.Join(installedApp(), "Contents", "MacOS", "clai-companion")))
	if err := os.MkdirAll(filepath.Dir(launchAgent()), 0o755); err != nil {
		return err
	}
	if err := os.WriteFile(launchAgent(), []byte(plist), 0o644); err != nil {
		return err
	}
	// The one just stopped may still be on its way out.
	var out []byte
	var err error
	for range 20 {
		if out, err = exec.Command("/bin/launchctl", "bootstrap", launchDomain(), launchAgent()).CombinedOutput(); err == nil {
			return nil
		}
		time.Sleep(250 * time.Millisecond)
	}
	return fmt.Errorf("starting the app failed: %s", strings.TrimSpace(string(out)))
}

func uninstallFiles() {
	_ = os.Remove(launchAgent())
	_ = os.RemoveAll(installedApp())
	// Last: this also ends the program if launchd started it.
	_ = exec.Command("/bin/launchctl", "bootout", launchDomain()+"/"+launchLabel).Run()
}

func xmlEscape(text string) string {
	return strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;").Replace(text)
}
