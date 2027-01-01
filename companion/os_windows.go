package main

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

const runKey = `Software\Microsoft\Windows\CurrentVersion\Run`

func tailscalePaths() []string {
	return []string{
		filepath.Join(os.Getenv("ProgramFiles"), "Tailscale", "tailscale.exe"),
		filepath.Join(os.Getenv("LOCALAPPDATA"), "Tailscale", "tailscale.exe"),
		"tailscale.exe",
	}
}

func computerName() string {
	name, _ := os.Hostname()
	return name
}

func userName() string  { return os.Getenv("USERNAME") }
func shellName() string { return "PowerShell" }

func askForFolders() {}

func hideWindow(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: windows.CREATE_NO_WINDOW}
}

func newProcessGroup(cmd *exec.Cmd) { hideWindow(cmd) }

func killGroup(cmd *exec.Cmd) {
	kill := exec.Command("taskkill", "/F", "/T", "/PID", strconv.Itoa(cmd.Process.Pid))
	hideWindow(kill)
	if kill.Run() != nil {
		_ = cmd.Process.Kill()
	}
}

// A PATH changed by an installer only reaches programs started afterwards, so
// it is read again. Output is UTF-8 whatever the system's code page.
const scriptStart = `$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = $OutputEncoding = New-Object System.Text.UTF8Encoding $false
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
`

// PowerShell doesn't pass on the exit code of the last program by itself.
const scriptEnd = `
if (-not $?) { if ($LASTEXITCODE) { exit $LASTEXITCODE } else { exit 1 } }
`

// shellCommand runs PowerShell on a script file, which avoids quoting trouble
// and the length limit of command lines. The mark at the start makes Windows
// PowerShell read the file as UTF-8.
func shellCommand(command string) (*exec.Cmd, func(), error) {
	file, err := os.CreateTemp("", "clai-*.ps1")
	if err != nil {
		return nil, nil, err
	}
	cleanup := func() { _ = os.Remove(file.Name()) }
	_, err = file.WriteString("\uFEFF" + scriptStart + command + scriptEnd)
	if err = errors.Join(err, file.Close()); err != nil {
		cleanup()
		return nil, nil, err
	}
	return exec.Command("powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", file.Name()), cleanup, nil
}

func openTarget(target string) error {
	return quickly(exec.Command("rundll32.exe", "url.dll,FileProtocolHandler", target))
}

// openApp tries the name as Windows itself knows it ("chrome", "notepad"),
// then as it is written in the Start menu.
func openApp(app, target string) error {
	cmd, cleanup, err := shellCommand(`$ErrorActionPreference = 'Stop'
try {
  if ($env:CLAI_TARGET) { Start-Process -FilePath $env:CLAI_APP -ArgumentList ('"' + $env:CLAI_TARGET + '"') }
  else { Start-Process -FilePath $env:CLAI_APP }
} catch {
  $known = Get-StartApps
  $hit = $known | Where-Object { $_.Name -eq $env:CLAI_APP } | Select-Object -First 1
  if (-not $hit) {
    $hit = $known | Where-Object { $_.Name.ToLower().Contains($env:CLAI_APP.ToLower()) } | Sort-Object { $_.Name.Length } | Select-Object -First 1
  }
  if (-not $hit) { Write-Output "There is no app called $env:CLAI_APP."; exit 1 }
  if ($env:CLAI_TARGET) { Write-Output "$($hit.Name) can't be given something to open. Open the target without naming an app."; exit 1 }
  Start-Process "shell:AppsFolder\$($hit.AppID)"
}`)
	if err != nil {
		return err
	}
	defer cleanup()
	cmd.Env = append(os.Environ(), "CLAI_APP="+app, "CLAI_TARGET="+target)
	return quickly(cmd)
}

func showProblem(text string) {
	message, _ := windows.UTF16PtrFromString(text)
	title, _ := windows.UTF16PtrFromString(appName)
	_, _ = windows.MessageBox(0, message, title, windows.MB_ICONERROR)
}

// ---------------------------------------------------------------------------
// Installing
// ---------------------------------------------------------------------------

func installedBinary() string {
	return filepath.Join(os.Getenv("LOCALAPPDATA"), "Programs", appName, appName+".exe")
}

func startMenuLink() string {
	return filepath.Join(os.Getenv("APPDATA"), "Microsoft", "Windows", "Start Menu", "Programs", appName+".lnk")
}

func isInstalled() bool {
	self, err := os.Executable()
	return err == nil && strings.EqualFold(self, installedBinary())
}

func installFiles() error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	if err := copyProgram(self, installedBinary()); err != nil {
		return err
	}
	key, _, err := registry.CreateKey(registry.CURRENT_USER, runKey, registry.SET_VALUE)
	if err != nil {
		return err
	}
	defer key.Close()
	if err := key.SetStringValue(appName, `"`+installedBinary()+`"`); err != nil {
		return err
	}
	// A way to start it again after quitting. Not worth failing over.
	if cmd, cleanup, err := shellCommand(`$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:CLAI_LINK)
$link.TargetPath = $env:CLAI_APP
$link.Save()`); err == nil {
		cmd.Env = append(os.Environ(), "CLAI_LINK="+startMenuLink(), "CLAI_APP="+installedBinary())
		hideWindow(cmd)
		_ = cmd.Run()
		cleanup()
	}
	return exec.Command(installedBinary()).Start()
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
	// A program that is running can be moved aside but not overwritten.
	_ = os.Remove(to + ".old")
	_ = os.Rename(to, to+".old")
	target, err := os.Create(to)
	if err != nil {
		return fmt.Errorf("could not write %s: %w", to, err)
	}
	_, err = io.Copy(target, source)
	return errors.Join(err, target.Close())
}

func uninstallFiles() {
	if key, err := registry.OpenKey(registry.CURRENT_USER, runKey, registry.SET_VALUE); err == nil {
		_ = key.DeleteValue(appName)
		key.Close()
	}
	_ = os.Remove(startMenuLink())
	if !isInstalled() {
		_ = os.RemoveAll(filepath.Dir(installedBinary()))
		return
	}
	// A running program can't delete itself, so something else does it a
	// moment after it ends.
	cmd := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
		"Start-Sleep 3; Remove-Item -Recurse -Force -LiteralPath $env:CLAI_FOLDER")
	cmd.Env = append(os.Environ(), "CLAI_FOLDER="+filepath.Dir(installedBinary()))
	cmd.Dir = os.TempDir()
	hideWindow(cmd)
	_ = cmd.Start()
}
