package sysproxy

import (
	"golang.org/x/sys/windows/registry"
	"os"
)

func system() map[string]string {
	key, err := registry.OpenKey(registry.CURRENT_USER, `Software\Microsoft\Windows\CurrentVersion\Internet Settings`, registry.QUERY_VALUE)
	if err != nil {
		return nil
	}
	defer key.Close()
	return read(key, os.Getenv)
}
