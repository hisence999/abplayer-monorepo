package sysproxy

import (
	"net/http"
	"reflect"
	"testing"
)

type fakeKey struct {
	enabled uint64
	value   string
}

func (f fakeKey) GetIntegerValue(name string) (uint64, uint32, error) {
	if name != "ProxyEnable" {
		panic(name)
	}
	return f.enabled, 4, nil
}
func (f fakeKey) GetStringValue(name string) (string, uint32, error) {
	if name != "ProxyServer" {
		panic(name)
	}
	return f.value, 1, nil
}

func TestInternetSettings(t *testing.T) {
	const addr = "http://127.0.0.1:7897"
	both := map[string]string{"HTTP_PROXY": addr, "HTTPS_PROXY": addr}
	for _, tc := range []struct {
		key       fakeKey
		env, want map[string]string
	}{
		{fakeKey{0, addr}, nil, map[string]string{}},
		{fakeKey{1, "127.0.0.1:7897"}, nil, both},
		{fakeKey{1, addr}, nil, both},
		{fakeKey{1, "http=proxy:80;https=https://secure:443;socks=other:8090"}, nil, map[string]string{"HTTP_PROXY": "http://proxy:80", "HTTPS_PROXY": "https://secure:443"}},
		{fakeKey{1, addr}, map[string]string{"HTTP_PROXY": "http://own"}, map[string]string{"HTTPS_PROXY": addr}},
		{fakeKey{1, addr}, map[string]string{"https_proxy": "http://own", "HTTP_PROXY": "http://other"}, map[string]string{}},
		{fakeKey{1, "file:///bad"}, nil, map[string]string{}},
	} {
		if got := read(tc.key, func(k string) string { return tc.env[k] }); !reflect.DeepEqual(got, tc.want) {
			t.Errorf("%v: got %v want %v", tc.key, got, tc.want)
		}
	}
}

func TestGoDownloadUsesEnv(t *testing.T) {
	t.Setenv("HTTPS_PROXY", "http://127.0.0.1:7901")
	t.Setenv("NO_PROXY", "localhost,127.0.0.1")
	req, _ := http.NewRequest("GET", "https://github.com", nil)
	u, err := http.ProxyFromEnvironment(req)
	if err != nil || u == nil || u.Host != "127.0.0.1:7901" {
		t.Fatal(u, err)
	}
}

func TestHasProxyEnv(t *testing.T) {
	if hasProxyEnv(func(string) string { return "" }) {
		t.Fatal("empty env reported proxy")
	}
	for _, key := range []string{"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"} {
		if !hasProxyEnv(func(k string) string {
			if k == key {
				return "http://127.0.0.1:7897"
			}
			return ""
		}) {
			t.Fatalf("did not detect %s", key)
		}
	}
}
