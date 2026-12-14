// Package sysproxy imports a user's Windows manual proxy into this process.
// Call once before net/http first caches the environment and before any children start.
package sysproxy

import (
	"net/url"
	"os"
	"strings"
)

type settings interface {
	GetIntegerValue(string) (uint64, uint32, error)
	GetStringValue(string) (string, uint32, error)
}

func endpoint(raw string) string {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return ""
	}
	if !strings.Contains(raw, "://") {
		raw = "http://" + raw
	}
	u, err := url.Parse(raw)
	if err != nil || u.Hostname() == "" || (u.Path != "" && u.Path != "/") || u.RawQuery != "" || u.Fragment != "" {
		return ""
	}
	switch u.Scheme {
	case "http", "https", "socks5", "socks5h":
		return u.String()
	}
	return ""
}

func read(key settings, getenv func(string) string) map[string]string {
	result := map[string]string{}
	enabled, _, err := key.GetIntegerValue("ProxyEnable")
	if err != nil || enabled != 1 {
		return result
	}
	server, _, err := key.GetStringValue("ProxyServer")
	if err != nil {
		return result
	}
	set := func(protocol, raw string) {
		name := strings.ToUpper(strings.TrimSpace(protocol)) + "_PROXY"
		if name != "HTTP_PROXY" && name != "HTTPS_PROXY" {
			return
		}
		if getenv(name) != "" || getenv(strings.ToLower(name)) != "" {
			return
		}
		if address := endpoint(raw); address != "" {
			result[name] = address
		}
	}
	if strings.Contains(server, "=") {
		for _, entry := range strings.Split(server, ";") {
			if proto, value, found := strings.Cut(entry, "="); found {
				set(proto, value)
			}
		}
	} else {
		set("http", server)
		set("https", server)
	}
	return result
}

// HasProxy reports whether the process environment has an HTTP(S) or ALL proxy
// configured (including any Windows manual proxy imported by Apply).
func HasProxy() bool {
	return hasProxyEnv(os.Getenv)
}

func hasProxyEnv(getenv func(string) string) bool {
	for _, k := range []string{"HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"} {
		if strings.TrimSpace(getenv(k)) != "" {
			return true
		}
	}
	return false
}

func Apply() error {
	for k, v := range system() {
		if err := os.Setenv(k, v); err != nil {
			return err
		}
	}
	// Keep service health checks and internal AVM tickets on this machine.
	if os.Getenv("NO_PROXY") == "" && os.Getenv("no_proxy") == "" {
		return os.Setenv("NO_PROXY", "localhost,127.0.0.1,::1")
	}
	return nil
}
