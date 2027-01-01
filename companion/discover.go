package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"sort"
	"strings"
	"sync"
	"time"
)

type node struct {
	DNSName string
	UserID  int64
	OS      string
	Online  bool
}

type tailscaleStatus struct {
	BackendState string
	Self         node
	Peer         map[string]node
}

type found struct{ Address, Name string }

var errNoTailscale = errors.New("Tailscale is not running on this computer")

func readTailscale() (tailscaleStatus, error) {
	var status tailscaleStatus
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	for _, path := range tailscalePaths() {
		cmd := exec.CommandContext(ctx, path, "status", "--json")
		cmd.Env = append(os.Environ(), "TAILSCALE_BE_CLI=1") // the Mac app is its own CLI
		hideWindow(cmd)
		out, err := cmd.Output()
		if err == nil && json.Unmarshal(out, &status) == nil {
			if status.BackendState != "Running" {
				return status, errNoTailscale
			}
			return status, nil
		}
	}
	return status, errNoTailscale
}

// candidates lists where TALOS could be. Only the user's own devices count:
// a tailnet can be shared with other people, and whichever TALOS this app
// connects to can run anything on this computer.
func candidates(status tailscaleStatus) []string {
	hosts := []string{}
	for _, peer := range status.Peer {
		if peer.Online && peer.UserID == status.Self.UserID && peer.OS != "iOS" && peer.OS != "android" {
			hosts = append(hosts, peer.DNSName)
		}
	}
	sort.Strings(hosts)
	list := []string{}
	for _, host := range append(hosts, status.Self.DNSName) {
		if host = strings.TrimSuffix(host, "."); host != "" {
			list = append(list, "https://"+host, "http://"+host+":8080")
		}
	}
	return list
}

// probe asks each address whether it is TALOS. A machine that answers on both
// of its addresses counts once, with the HTTPS one.
func probe(addresses []string) []found {
	ctx, cancel := context.WithTimeout(context.Background(), 6*time.Second)
	defer cancel()
	names := make([]string, len(addresses))
	var wait sync.WaitGroup
	for i, address := range addresses {
		wait.Add(1)
		go func() {
			defer wait.Done()
			if name, err := newClient(config{Server: address}).hello(ctx); err == nil {
				names[i] = name
				if name == "" {
					names[i] = "TALOS"
				}
			}
		}()
	}
	wait.Wait()
	list, seen := []found{}, map[string]bool{}
	for i, address := range addresses {
		host := strings.Split(strings.SplitN(address, "://", 2)[1], ":")[0]
		if names[i] != "" && !seen[host] {
			seen[host] = true
			list = append(list, found{address, names[i]})
		}
	}
	return list
}

func findTalos() ([]found, error) {
	status, err := readTailscale()
	if err != nil {
		return nil, err
	}
	return probe(candidates(status)), nil
}
