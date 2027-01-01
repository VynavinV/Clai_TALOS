package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

const (
	maxOutput = 60_000  // characters kept of each of stdout and stderr
	maxText   = 200_000 // characters of a text file sent to the model
)

type jobArgs struct {
	Command    string `json:"command"`
	Cwd        string `json:"cwd"`
	Background bool   `json:"background"`
	TimeoutS   int    `json:"timeout_s"`
	Target     string `json:"target"`
	App        string `json:"app"`
	Path       string `json:"path"`
	Content    string `json:"content"`
	Name       string `json:"name"`
	Data       []byte `json:"data"` // base64 in JSON
	MaxBytes   int64  `json:"max_bytes"`
}

func (j job) summary() string {
	detail := strings.TrimSpace(strings.Join([]string{j.Args.Command, j.Args.App, j.Args.Target, j.Args.Path}, " "))
	return j.Action + ": " + strings.ReplaceAll(detail, "\n", "\n    ")
}

func (j job) do(ctx context.Context) map[string]any {
	actions := map[string]func(context.Context, jobArgs) (map[string]any, error){
		"run": runCommand, "open": openJob, "read": readText, "write": writeText, "fetch": fetchFile, "store": storeFile,
	}
	action := actions[j.Action]
	if action == nil {
		return map[string]any{"error": "This companion app is too old for that. Update it from the dashboard's Companion page."}
	}
	result, err := action(ctx, j.Args)
	if err != nil {
		result = map[string]any{"error": err.Error()}
	}
	if hint := permissionHint(result); hint != "" {
		result["hint"] = hint
	}
	return result
}

// permissionHint explains macOS's own privacy prompts, which otherwise look
// like a broken file system.
func permissionHint(result map[string]any) string {
	text := fmt.Sprint(result["error"], result["stderr"])
	if runtime.GOOS != "darwin" || !strings.Contains(strings.ToLower(text), "operation not permitted") {
		return ""
	}
	return "macOS is blocking this. The user has to allow Clai Companion in System Settings > Privacy & Security, " +
		"under Files and Folders or Full Disk Access."
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------

// clipped keeps the beginning and the end of a long output.
type clipped struct {
	mu         sync.Mutex
	head, tail []byte
	dropped    int
}

func (c *clipped) Write(p []byte) (int, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	size := len(p)
	if room := maxOutput/2 - len(c.head); room > 0 {
		n := min(room, len(p))
		c.head = append(c.head, p[:n]...)
		p = p[n:]
	}
	c.tail = append(c.tail, p...)
	if extra := len(c.tail) - maxOutput/2; extra > 0 {
		c.dropped += extra
		c.tail = append(c.tail[:0], c.tail[extra:]...)
	}
	return size, nil
}

func (c *clipped) String() string {
	c.mu.Lock()
	defer c.mu.Unlock()
	middle := ""
	if c.dropped > 0 {
		middle = fmt.Sprintf("\n[... %d characters left out ...]\n", c.dropped)
	}
	return strings.ToValidUTF8(string(c.head)+middle+string(c.tail), "\uFFFD")
}

func runCommand(ctx context.Context, args jobArgs) (map[string]any, error) {
	dir, err := expandPath(args.Cwd)
	if err != nil {
		return nil, err
	}
	if info, err := os.Stat(dir); err != nil {
		return nil, err
	} else if !info.IsDir() {
		return nil, fmt.Errorf("%s is not a folder", dir)
	}
	cmd, cleanup, err := shellCommand(args.Command)
	if err != nil {
		return nil, err
	}
	cmd.Dir = dir
	newProcessGroup(cmd)
	if args.Background {
		return startBackground(ctx, cmd, cleanup)
	}
	defer cleanup()

	var stdout, stderr clipped
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	// Something the command left running may hold on to its output.
	cmd.WaitDelay = 2 * time.Second
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()

	timeout := time.NewTimer(time.Duration(max(args.TimeoutS, 1)) * time.Second)
	defer timeout.Stop()
	result := map[string]any{}
	select {
	case err = <-done:
		var failed *exec.ExitError
		if err != nil && !errors.As(err, &failed) && !errors.Is(err, exec.ErrWaitDelay) {
			return nil, err
		}
	case <-timeout.C:
		killGroup(cmd)
		<-done
		result["error"] = fmt.Sprintf("Stopped after %d seconds. Use a longer timeout_s, or background for something that keeps running.", args.TimeoutS)
	case <-ctx.Done():
		killGroup(cmd)
		<-done
		result["error"] = "Cancelled."
	}
	result["stdout"], result["stderr"], result["exit_code"] = stdout.String(), stderr.String(), cmd.ProcessState.ExitCode()
	return result, nil
}

// startBackground leaves a command running with its output in a file. It
// watches the first moments, when a server with a taken port would fail.
func startBackground(ctx context.Context, cmd *exec.Cmd, cleanup func()) (map[string]any, error) {
	folder := configFile("background")
	if err := os.MkdirAll(folder, 0o700); err != nil {
		cleanup()
		return nil, err
	}
	output, err := os.Create(filepath.Join(folder, time.Now().Format("20060102-150405.000")+".log"))
	if err != nil {
		cleanup()
		return nil, err
	}
	defer output.Close()
	cmd.Stdout, cmd.Stderr = output, output
	if err := cmd.Start(); err != nil {
		cleanup()
		return nil, err
	}
	done := make(chan error, 1)
	go func() {
		done <- cmd.Wait()
		cleanup()
	}()
	select {
	case <-done:
		text, _ := os.ReadFile(output.Name())
		var short clipped
		_, _ = short.Write(text)
		return map[string]any{"status": "already finished", "exit_code": cmd.ProcessState.ExitCode(), "output": short.String()}, nil
	case <-ctx.Done():
		killGroup(cmd)
		return nil, errors.New("cancelled")
	case <-time.After(2 * time.Second):
		return map[string]any{"status": "running", "pid": cmd.Process.Pid, "log": output.Name()}, nil
	}
}

// ---------------------------------------------------------------------------
// Opening links, files and apps
// ---------------------------------------------------------------------------

// Two letters at least, so that C:\ is a path.
var urlPattern = regexp.MustCompile(`^[a-zA-Z][a-zA-Z0-9+.-]+:`)

func openJob(_ context.Context, args jobArgs) (map[string]any, error) {
	target, app := strings.TrimSpace(args.Target), strings.TrimSpace(args.App)
	if target != "" && !urlPattern.MatchString(target) {
		path, err := expandPath(target)
		if err != nil {
			return nil, err
		}
		if _, err := os.Stat(path); err == nil {
			target = path
		} else if app == "" && !strings.ContainsAny(target, `/\`) {
			target, app = "", target // just a name: an app
		} else {
			return nil, err
		}
	}
	var err error
	if app == "" {
		err = openTarget(target)
	} else {
		err = openApp(app, target)
	}
	if err != nil {
		return nil, err
	}
	return map[string]any{"status": "opened"}, nil
}

// quickly runs a helper that hands over to another program and returns. One
// that stays is the program itself, which means it worked.
func quickly(cmd *exec.Cmd) error {
	var output clipped
	cmd.Stdout, cmd.Stderr = &output, &output
	cmd.WaitDelay = time.Second
	newProcessGroup(cmd)
	if err := cmd.Start(); err != nil {
		return err
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	select {
	case err := <-done:
		if err != nil && !errors.Is(err, exec.ErrWaitDelay) {
			return errors.New(strings.TrimSpace(output.String() + " (" + err.Error() + ")"))
		}
	case <-time.After(10 * time.Second):
	}
	return nil
}

// ---------------------------------------------------------------------------
// Files
// ---------------------------------------------------------------------------

// expandPath accepts ~ and paths relative to the home folder.
func expandPath(path string) (string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	path = strings.TrimSpace(path)
	if path == "~" || strings.HasPrefix(path, "~/") || strings.HasPrefix(path, `~\`) {
		path = path[1:]
	} else if filepath.IsAbs(path) {
		return filepath.Clean(path), nil
	}
	return filepath.Join(home, path), nil
}

func readText(_ context.Context, args jobArgs) (map[string]any, error) {
	path, err := expandPath(args.Path)
	if err != nil {
		return nil, err
	}
	info, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	if info.IsDir() {
		return nil, fmt.Errorf("%s is a folder. List it with run", path)
	}
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, maxText+1))
	if err != nil {
		return nil, err
	}
	cut := len(data) > maxText
	if cut {
		data = data[:maxText]
		// Don't end in the middle of a character.
		for i := 0; i < utf8.UTFMax && !utf8.Valid(data); i++ {
			data = data[:len(data)-1]
		}
	}
	if bytes.IndexByte(data, 0) >= 0 || !utf8.Valid(data) {
		return nil, errors.New("that is not a text file. Use copy_from instead")
	}
	result := map[string]any{"path": path, "content": string(data)}
	if cut {
		result["note"] = fmt.Sprintf("Only the first %d of %d bytes. Use run to read other parts.", len(data), info.Size())
	}
	return result, nil
}

// replaceFile writes next to the file and swaps it in, so that a failure never
// leaves half a file behind.
func replaceFile(path string, data []byte) error {
	if real, err := filepath.EvalSymlinks(path); err == nil {
		path = real
	}
	mode := os.FileMode(0o644)
	if info, err := os.Stat(path); err == nil {
		mode = info.Mode().Perm()
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	temp, err := os.CreateTemp(filepath.Dir(path), ".clai-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	_, err = temp.Write(data)
	if err = errors.Join(err, temp.Chmod(mode), temp.Close()); err != nil {
		return err
	}
	return os.Rename(temp.Name(), path)
}

func writeText(_ context.Context, args jobArgs) (map[string]any, error) {
	path, err := expandPath(args.Path)
	if err != nil {
		return nil, err
	}
	if err := replaceFile(path, []byte(args.Content)); err != nil {
		return nil, err
	}
	return map[string]any{"status": "written", "path": path, "bytes": len(args.Content)}, nil
}

func fetchFile(_ context.Context, args jobArgs) (map[string]any, error) {
	path, err := expandPath(args.Path)
	if err != nil {
		return nil, err
	}
	info, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	if info.IsDir() {
		return nil, fmt.Errorf("%s is a folder. Zip it with run first", path)
	}
	if info.Size() > args.MaxBytes {
		return nil, fmt.Errorf("%s is over %d MB. Use `tailscale file cp` instead", path, args.MaxBytes>>20)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	return map[string]any{"name": filepath.Base(path), "data": base64.StdEncoding.EncodeToString(data)}, nil
}

func storeFile(_ context.Context, args jobArgs) (map[string]any, error) {
	path, err := expandPath(args.Path)
	if err != nil {
		return nil, err
	}
	if info, err := os.Stat(path); (err == nil && info.IsDir()) || strings.HasSuffix(args.Path, "/") {
		path = filepath.Join(path, filepath.Base(args.Name))
	}
	if err := replaceFile(path, args.Data); err != nil {
		return nil, err
	}
	return map[string]any{"status": "saved", "path": path, "bytes": len(args.Data)}, nil
}

// ---------------------------------------------------------------------------
// The environment commands run in
// ---------------------------------------------------------------------------

const envMarker = "__CLAI_ENV__"

func printEnvironment() {
	env := slices.DeleteFunc(os.Environ(), func(entry string) bool { return strings.HasPrefix(entry, "CLAI_SELF=") })
	data, _ := json.Marshal(env)
	fmt.Print(envMarker, string(data), envMarker)
}

// parseEnvironment finds printEnvironment's output among whatever the shell's
// startup files printed around it.
func parseEnvironment(output string) []string {
	parts := strings.Split(output, envMarker)
	var env []string
	if len(parts) != 3 || json.Unmarshal([]byte(parts[1]), &env) != nil {
		return nil
	}
	return env
}
