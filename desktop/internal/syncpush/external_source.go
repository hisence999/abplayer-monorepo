package syncpush

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/crypto"
)

// ExternalSourceSecret holds the DPAPI-protected credential scoped to one origin.
type ExternalSourceSecret struct {
	Origin    string    `json:"origin"`
	Secret    string    `json:"secret"`
	UpdatedAt time.Time `json:"updated_at"`
}

func externalSecretStorePath() string {
	return filepath.Join(config.ConfigDir(), "ext_source.dpapi")
}

// LoadExternalSourceSecret decrypts the stored credential for an external media source.
func LoadExternalSourceSecret() (ExternalSourceSecret, error) {
	raw, err := os.ReadFile(externalSecretStorePath())
	if err != nil {
		if os.IsNotExist(err) {
			return ExternalSourceSecret{}, nil
		}
		return ExternalSourceSecret{}, err
	}
	plain, err := crypto.Unprotect(raw)
	if err != nil {
		return ExternalSourceSecret{}, err
	}
	var s ExternalSourceSecret
	if err := json.Unmarshal(plain, &s); err != nil {
		return ExternalSourceSecret{}, err
	}
	s.Origin = strings.TrimRight(strings.TrimSpace(s.Origin), "/")
	return s, nil
}

// SaveExternalSourceSecret encrypts and atomically saves the credential via DPAPI.
func SaveExternalSourceSecret(origin, secret string) error {
	origin = strings.TrimRight(strings.TrimSpace(origin), "/")
	secret = strings.TrimSpace(secret)
	if origin == "" || secret == "" {
		return ClearExternalSourceSecret()
	}
	if err := os.MkdirAll(config.ConfigDir(), 0o700); err != nil {
		return err
	}
	plain, err := json.Marshal(ExternalSourceSecret{
		Origin:    origin,
		Secret:    secret,
		UpdatedAt: time.Now(),
	})
	if err != nil {
		return err
	}
	enc, err := crypto.Protect(plain)
	if err != nil {
		return err
	}
	tmp := externalSecretStorePath() + ".tmp"
	if err := os.WriteFile(tmp, enc, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, externalSecretStorePath())
}

// ClearExternalSourceSecret removes the DPAPI-encrypted external source credential file.
func ClearExternalSourceSecret() error {
	err := os.Remove(externalSecretStorePath())
	if os.IsNotExist(err) {
		return nil
	}
	return err
}

// ValidateExternalOrigin validates that raw is an http(s) origin without credentials, path or query.
func ValidateExternalOrigin(raw string) (string, bool) {
	s := strings.TrimRight(strings.TrimSpace(raw), "/")
	if s == "" {
		return "", false
	}
	for _, r := range s {
		if r <= 0x20 || r == 0x7f || r == '@' || r == '\\' {
			return "", false
		}
	}
	if !strings.Contains(s, "://") {
		s = "http://" + s
	}
	u, err := url.Parse(s)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.User != nil || u.Host == "" || u.Hostname() == "" {
		return "", false
	}
	if u.Path != "" || u.RawQuery != "" || u.Fragment != "" {
		return "", false
	}
	return strings.ToLower(u.Scheme) + "://" + u.Host, true
}

// IsLoopbackOrigin reports whether a validated origin points to localhost / loopback.
func IsLoopbackOrigin(origin string) bool {
	u, err := url.Parse(origin)
	if err != nil {
		return false
	}
	h := strings.ToLower(strings.TrimSpace(u.Hostname()))
	return h == "localhost" || h == "127.0.0.1" || h == "::1"
}

// ProbeExternalSource tests reachability and authentication against a tvcore-1 HTTP gateway.
func ProbeExternalSource(ctx context.Context, origin, authMode, secret string) (string, error) {
	norm, ok := ValidateExternalOrigin(origin)
	if !ok {
		return "", errors.New("外部源地址无效，请填写 http(s)://主机:端口")
	}
	mode := config.NormalizeExternalAuthMode(authMode)
	secret = strings.TrimSpace(secret)
	client := &http.Client{
		Timeout: 6 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}

	var cookieHeader string
	if mode == "password" && secret != "" {
		body, _ := json.Marshal(map[string]string{"password": secret})
		req, err := http.NewRequestWithContext(ctx, http.MethodPost, norm+"/login", bytes.NewReader(body))
		if err != nil {
			return "", err
		}
		req.Header.Set("Content-Type", "application/json")
		resp, err := client.Do(req)
		if err != nil {
			return "", fmt.Errorf("无法连接外部源：%w", err)
		}
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 8192))
		resp.Body.Close()
		if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
			return "", errors.New("访问口令错误")
		}
		if resp.StatusCode != http.StatusNoContent && resp.StatusCode != http.StatusOK {
			return "", fmt.Errorf("登录接口返回 HTTP %d", resp.StatusCode)
		}
		var cookies []string
		for _, ck := range resp.Cookies() {
			if ck.Name != "" && ck.Value != "" && ck.MaxAge >= 0 {
				cookies = append(cookies, ck.Name+"="+ck.Value)
			}
		}
		cookieHeader = strings.Join(cookies, "; ")
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, norm+"/api/v1/health", nil)
	if err != nil {
		return "", err
	}
	if mode == "bearer" && secret != "" {
		req.Header.Set("Authorization", "Bearer "+secret)
	} else if cookieHeader != "" {
		req.Header.Set("Cookie", cookieHeader)
	}
	resp, err := client.Do(req)
	if err != nil {
		return "", fmt.Errorf("无法连接外部源：%w", err)
	}
	raw, _ := io.ReadAll(io.LimitReader(resp.Body, 16384))
	resp.Body.Close()
	if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return "", errors.New("鉴权失败，请检查口令或令牌")
	}
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("健康检查返回 HTTP %d", resp.StatusCode)
	}
	var health struct {
		OK      bool   `json:"ok"`
		Version string `json:"version"`
	}
	if err := json.Unmarshal(raw, &health); err != nil || !health.OK {
		return "", errors.New("外部源健康检查响应无效（非标准 tvcore-1 接口）")
	}
	if health.Version != "" && !strings.HasPrefix(strings.ToLower(health.Version), "tvcore-") {
		return "", fmt.Errorf("不支持的外部源协议版本：%s", health.Version)
	}
	if health.Version == "" {
		return "ok", nil
	}
	return health.Version, nil
}
