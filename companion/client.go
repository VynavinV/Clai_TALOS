package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"os"
	"runtime"
	"strings"
	"time"
)

// pollTimeout is a little longer than the 25 seconds TALOS holds a poll.
const pollTimeout = 40 * time.Second

var (
	errNotConnected = errors.New("this computer is not connected to Clai")
	errExpired      = errors.New("the request expired")
)

// client talks to /api/companion on one TALOS.
type client struct {
	config
	http *http.Client
}

func newClient(cfg config) *client {
	return &client{config: cfg, http: &http.Client{
		// The server decides what runs here, so never be sent to another one.
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}
}

func (c *client) request(ctx context.Context, method, path string, body, into any) error {
	var payload io.Reader
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return err
		}
		payload = bytes.NewReader(data)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.Server+"/api/companion/"+path, payload)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	if c.Token != "" {
		req.Header.Set("Authorization", "Bearer "+c.Token)
	}
	res, err := c.http.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	switch {
	case res.StatusCode == http.StatusUnauthorized:
		return errNotConnected
	case res.StatusCode != http.StatusOK:
		text, _ := io.ReadAll(io.LimitReader(res.Body, 300))
		return fmt.Errorf("TALOS answered %s: %s", res.Status, text)
	}
	return json.NewDecoder(res.Body).Decode(into)
}

func (c *client) hello(ctx context.Context) (string, error) {
	var reply struct {
		Talos bool   `json:"talos"`
		Name  string `json:"name"`
	}
	err := c.request(ctx, "GET", "hello", nil, &reply)
	if err == nil && !reply.Talos {
		err = errors.New("that is not TALOS")
	}
	return reply.Name, err
}

// askToPair returns the page where the user approves this computer.
func (c *client) askToPair(ctx context.Context) (string, error) {
	var reply struct {
		URL string `json:"url"`
	}
	err := c.request(ctx, "POST", "pair", map[string]string{"name": computerName(), "platform": runtime.GOOS}, &reply)
	return c.Server + reply.URL, err
}

func (c *client) pairApproved(ctx context.Context) (bool, error) {
	var reply struct {
		Status string `json:"status"`
	}
	err := c.request(ctx, "GET", "pair", nil, &reply)
	if err != nil && strings.Contains(err.Error(), "404") {
		err = errExpired
	}
	return reply.Status == "approved", err
}

type job struct {
	ID     string  `json:"id"`
	Action string  `json:"action"`
	Args   jobArgs `json:"args"`
}

type orders struct {
	Jobs   []job    `json:"jobs"`
	Cancel []string `json:"cancel"`
}

func (c *client) poll(ctx context.Context, running []string, wait bool) (orders, error) {
	ctx, cancel := context.WithTimeout(ctx, pollTimeout)
	defer cancel()
	home, _ := os.UserHomeDir()
	var reply orders
	err := c.request(ctx, "POST", "jobs", map[string]any{
		"running": running,
		"wait":    wait,
		"info":    map[string]string{"version": version, "user": userName(), "home": home, "shell": shellName()},
	}, &reply)
	return reply, err
}

func (c *client) sendResult(ctx context.Context, id string, result map[string]any) error {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	var reply struct{}
	return c.request(ctx, "POST", "result", map[string]any{"id": id, "result": result}, &reply)
}

func (c *client) leave() error {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	var reply struct{}
	return c.request(ctx, "POST", "leave", map[string]string{}, &reply)
}

var tailnet = netip.MustParsePrefix("100.64.0.0/10")

// cleanAddress turns what someone typed into a server address. Whoever answers
// there controls this computer, so the connection has to be one nobody else
// can answer: HTTPS, Tailscale, or this computer itself.
func cleanAddress(text string) (string, error) {
	text = strings.TrimSpace(text)
	if text == "" {
		return "", errors.New("Enter the address of your dashboard.")
	}
	if !strings.Contains(text, "://") {
		text = "https://" + text
	}
	address, err := url.Parse(text)
	if err != nil || address.Host == "" || address.User != nil || (address.Scheme != "https" && address.Scheme != "http") {
		return "", errors.New("That doesn't look like an address.")
	}
	if address.Scheme == "http" && !privateHost(address.Hostname()) {
		return "", errors.New("Plain http only works over Tailscale. Use the https address of your dashboard.")
	}
	return address.Scheme + "://" + address.Host, nil
}

func privateHost(host string) bool {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	found, err := net.DefaultResolver.LookupNetIP(ctx, "ip4", host)
	if err != nil || len(found) == 0 {
		return false
	}
	for _, ip := range found {
		if ip = ip.Unmap(); !ip.IsLoopback() && !tailnet.Contains(ip) {
			return false
		}
	}
	return true
}
