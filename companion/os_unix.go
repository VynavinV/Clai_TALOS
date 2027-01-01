//go:build !windows

package main

import (
	"context"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"
)

func hideWindow(*exec.Cmd) {}

// newProcessGroup also detaches the command from any terminal, so nothing can
// stop to ask a question nobody sees.
func newProcessGroup(cmd *exec.Cmd) { cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true} }

func killGroup(cmd *exec.Cmd) { _ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }

func loginShell() string {
	if shell := os.Getenv("SHELL"); shell != "" {
		return shell
	}
	return "/bin/sh"
}

// shellName is the shell commands are written for. Others, like fish, have
// their own syntax, so those users get plain sh.
func shellName() string {
	if name := filepath.Base(loginShell()); name == "zsh" || name == "bash" {
		return name
	}
	return "sh"
}

func shellCommand(command string) (*exec.Cmd, func(), error) {
	shell := "/bin/sh"
	if shellName() != "sh" {
		shell = loginShell()
	}
	cmd := exec.Command(shell, "-c", command)
	cmd.Env = append(loginEnvironment(), sessionEnvironment()...)
	return cmd, func() {}, nil
}

// loginEnvironment is what a new terminal window would have. Background apps
// start with almost no PATH, and tools like nvm are set up in the startup files
// of interactive shells. It is read each time, because the last command may
// have installed something.
func loginEnvironment() []string {
	self, err := os.Executable()
	if err != nil {
		return os.Environ()
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, loginShell(), "-ilc", `"$CLAI_SELF" --print-env`)
	cmd.Env = append(os.Environ(), "CLAI_SELF="+self)
	cmd.WaitDelay = time.Second
	newProcessGroup(cmd)
	output, err := cmd.Output()
	if env := parseEnvironment(string(output)); env != nil {
		return env
	}
	log.Print("could not read the login shell's environment: ", err)
	return os.Environ()
}
