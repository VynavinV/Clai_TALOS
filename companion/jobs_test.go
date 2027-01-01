package main

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

// TestMain lets the test binary stand in for the app when a login shell is
// asked for its environment.
func TestMain(m *testing.M) {
	for _, arg := range os.Args[1:] {
		if arg == "--print-env" {
			printEnvironment()
			return
		}
	}
	os.Exit(m.Run())
}

// pick returns the PowerShell version of a command on Windows.
func pick(unix, windows string) string {
	if runtime.GOOS == "windows" {
		return windows
	}
	return unix
}

func do(t *testing.T, action string, args jobArgs) map[string]any {
	t.Helper()
	return job{ID: "1", Action: action, Args: args}.do(context.Background())
}

func TestRun(t *testing.T) {
	t.Parallel()
	dir := t.TempDir()
	result := do(t, "run", jobArgs{
		Command:  pick("echo héllo; echo oops >&2; pwd; exit 3", "Write-Output héllo; [Console]::Error.WriteLine('oops'); (Get-Location).Path; exit 3"),
		Cwd:      dir,
		TimeoutS: 60,
	})
	out := result["stdout"].(string)
	if !strings.Contains(out, "héllo") || !strings.Contains(out, filepath.Base(dir)) {
		t.Errorf("stdout: %q", out)
	}
	if !strings.Contains(result["stderr"].(string), "oops") || result["exit_code"] != 3 {
		t.Errorf("result: %v", result)
	}
}

func TestRunReportsFailuresOfPrograms(t *testing.T) {
	t.Parallel()
	result := do(t, "run", jobArgs{Command: pick("ls /does/not/exist", "cmd /c exit 7"), TimeoutS: 60})
	if result["exit_code"] == 0 {
		t.Errorf("a failed command looked fine: %v", result)
	}
}

func TestRunStopsAtItsLimitWithEverythingItStarted(t *testing.T) {
	t.Parallel()
	marker := filepath.Join(t.TempDir(), "marker")
	began := time.Now()
	result := do(t, "run", jobArgs{
		Command:  pick("echo early; (sleep 4; touch '"+marker+"') & sleep 30", "Write-Output early; Start-Sleep 30"),
		TimeoutS: pickInt(2, 5),
	})
	if result["error"] == nil || !strings.Contains(result["stdout"].(string), "early") {
		t.Errorf("result: %v", result)
	}
	if took := time.Since(began); took > 20*time.Second {
		t.Errorf("took %v", took)
	}
	if runtime.GOOS != "windows" {
		time.Sleep(3 * time.Second)
		if _, err := os.Stat(marker); err == nil {
			t.Error("a child process outlived the command")
		}
	}
}

func pickInt(unix, windows int) int {
	if runtime.GOOS == "windows" {
		return windows
	}
	return unix
}

func TestRunDoesNotWaitForWhatACommandLeavesRunning(t *testing.T) {
	t.Parallel()
	if runtime.GOOS == "windows" {
		t.Skip("the command is a Unix shell one")
	}
	began := time.Now()
	result := do(t, "run", jobArgs{Command: "sleep 20 & echo $!", TimeoutS: 15})
	if result["exit_code"] != 0 || time.Since(began) > 14*time.Second {
		t.Errorf("took %v: %v", time.Since(began), result)
	}
	do(t, "run", jobArgs{Command: "kill " + strings.TrimSpace(result["stdout"].(string)), TimeoutS: 15})
}

func TestBackground(t *testing.T) {
	useTempHome(t)
	running := do(t, "run", jobArgs{Command: pick("echo up; sleep 30", "Write-Output up; Start-Sleep 30"), Background: true})
	if running["status"] != "running" {
		t.Fatalf("result: %v", running)
	}
	pid := running["pid"].(int)
	process, err := os.FindProcess(pid)
	if err != nil {
		t.Fatal(err)
	}
	_ = process.Kill()
	_, _ = process.Wait()

	failed := do(t, "run", jobArgs{Command: "exit 4", Background: true})
	if runtime.GOOS != "windows" && (failed["status"] != "already finished" || failed["exit_code"] != 4) {
		t.Errorf("result: %v", failed)
	}
}

func TestLongOutputKeepsBothEnds(t *testing.T) {
	var c clipped
	for range 50 {
		_, _ = c.Write([]byte(strings.Repeat("x", 10_000)))
	}
	_, _ = c.Write([]byte("the end"))
	text := c.String()
	if len(text) > maxOutput+100 || !strings.HasSuffix(text, "the end") || !strings.Contains(text, "left out") {
		t.Errorf("%d characters ending in %q", len(text), text[len(text)-20:])
	}
}

func TestFiles(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "new", "a.txt")
	if result := do(t, "write", jobArgs{Path: path, Content: "line é\n"}); result["error"] != nil {
		t.Fatal(result)
	}
	if runtime.GOOS != "windows" {
		if err := os.Chmod(path, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	do(t, "write", jobArgs{Path: path, Content: "again é\n"})
	if result := do(t, "read", jobArgs{Path: path}); result["content"] != "again é\n" {
		t.Error(result)
	}
	if info, _ := os.Stat(path); runtime.GOOS != "windows" && info.Mode().Perm() != 0o755 {
		t.Errorf("the mode changed to %v", info.Mode())
	}
	if left, _ := os.ReadDir(filepath.Dir(path)); len(left) != 1 {
		t.Errorf("left behind: %v", left)
	}

	got := do(t, "fetch", jobArgs{Path: path, MaxBytes: 100})
	data, _ := base64.StdEncoding.DecodeString(got["data"].(string))
	if got["name"] != "a.txt" || string(data) != "again é\n" {
		t.Error(got)
	}
	if got := do(t, "fetch", jobArgs{Path: path, MaxBytes: 2}); got["error"] == nil {
		t.Error("a file over the limit was sent")
	}
	do(t, "store", jobArgs{Path: dir, Name: "b.bin", Data: []byte{0, 1, 2}})
	if got := do(t, "read", jobArgs{Path: filepath.Join(dir, "b.bin")}); got["error"] == nil {
		t.Error("a binary file was read as text")
	}
}

func TestReadingALongFileEndsBetweenCharacters(t *testing.T) {
	path := filepath.Join(t.TempDir(), "long.txt")
	_ = os.WriteFile(path, []byte("x"+strings.Repeat("é", maxText)), 0o600)
	result := do(t, "read", jobArgs{Path: path})
	if result["note"] == nil || !strings.HasSuffix(result["content"].(string), "é") {
		t.Errorf("error %v, note %v", result["error"], result["note"])
	}
}

func TestPaths(t *testing.T) {
	home, _ := os.UserHomeDir()
	for given, want := range map[string]string{
		"": home, "~": home, "~/a b": filepath.Join(home, "a b"), "Documents": filepath.Join(home, "Documents"), home: home,
	} {
		if got, err := expandPath(given); err != nil || got != want {
			t.Errorf("%q became %q, %v", given, got, err)
		}
	}
	for text, isURL := range map[string]bool{"https://a.b": true, "mailto:a@b": true, "spotify:x": true, `C:\a`: false, "/a": false} {
		if urlPattern.MatchString(text) != isURL {
			t.Errorf("%q: link is %v", text, !isURL)
		}
	}
}

func TestEnvironmentIsFoundAmongStartupNoise(t *testing.T) {
	env := parseEnvironment("Welcome!\n" + envMarker + `["A=1\n2","B="]` + envMarker + "\nbye")
	if len(env) != 2 || env[0] != "A=1\n2" {
		t.Errorf("%q", env)
	}
	if parseEnvironment("nothing") != nil {
		t.Error("made something up")
	}
}

func TestUnknownActionsSayToUpdate(t *testing.T) {
	if result := do(t, "teleport", jobArgs{}); !strings.Contains(result["error"].(string), "too old") {
		t.Error(result)
	}
}
