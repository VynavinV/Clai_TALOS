package main

import (
	"encoding/json"
	"log"
	"os"
	"path/filepath"
)

type config struct {
	Server string `json:"server"`
	Token  string `json:"token"`
}

func configDir() string {
	base, err := os.UserConfigDir()
	if err != nil {
		base = os.TempDir()
	}
	return filepath.Join(base, appName)
}

func configFile(name string) string { return filepath.Join(configDir(), name) }

func loadConfig() config {
	var cfg config
	data, err := os.ReadFile(configFile("config.json"))
	if err == nil {
		err = json.Unmarshal(data, &cfg)
	}
	if err != nil && !os.IsNotExist(err) {
		log.Print("could not read the settings: ", err)
	}
	return cfg
}

func (cfg config) save() { writeJSON("config.json", cfg) }

// writeJSON stores a file only this user can read: both files hold secrets.
func writeJSON(name string, value any) {
	data, err := json.MarshalIndent(value, "", "  ")
	if err == nil {
		if err = os.MkdirAll(configDir(), 0o700); err == nil {
			err = os.WriteFile(configFile(name), data, 0o600)
		}
	}
	if err != nil {
		log.Printf("could not save %s: %v", name, err)
	}
}

// openActivityLog records what was done on this computer, where its owner can
// read it. The previous log is kept once it has grown large.
func openActivityLog() {
	path := configFile("activity.log")
	_ = os.MkdirAll(configDir(), 0o700)
	if info, err := os.Stat(path); err == nil && info.Size() > 2<<20 {
		_ = os.Rename(path, path+".old")
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		log.Print("no activity log: ", err)
		return
	}
	log.SetOutput(file)
}
