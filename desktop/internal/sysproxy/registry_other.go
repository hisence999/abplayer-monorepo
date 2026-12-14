//go:build !windows

package sysproxy

func system() map[string]string { return nil }
