package avm

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"

	"ab-player-desktop/internal/config"
)

// Video, photo and AVM scanner roots are independent. Only the loopback
// manager can inspect or change the lists. Zero value selects video shares.
type FolderTarget struct {
	ID      string
	Port    int
	Library bool
	Photos  bool
}

type LibraryFolders struct {
	LibraryID   string        `json:"library_id"`
	Paths       []string      `json:"paths"`
	Scanning    bool          `json:"scanning"`
	Started     bool          `json:"started"`
	ScanMessage string        `json:"scan_message"`
	ScanError   bool          `json:"scan_error"`
	MinSizeMB   float64       `json:"min_size_mb"`
	Scrape      *ScrapeStatus `json:"scrape,omitempty"`
}

type ScrapeStatus struct {
	Enabled  bool   `json:"enabled"`
	Auto     bool   `json:"auto"`
	Pending  int    `json:"pending"`
	Running  bool   `json:"running"`
	Done     int    `json:"done"`
	Total    int    `json:"total"`
	Message  string `json:"message"`
	Deferred bool   `json:"deferred"`
}

type FolderUpdate struct {
	LibraryID          string   `json:"library_id"`
	Previous           []string `json:"previous"`
	Paths              []string `json:"paths"`
	Rescan             bool     `json:"rescan,omitempty"`
	MinSizeMB          *float64 `json:"min_size_mb,omitempty"`
	PreviousMinSizeMB  *float64 `json:"previous_min_size_mb,omitempty"`
	AutoScrape         *bool    `json:"auto_scrape,omitempty"`
	PreviousAutoScrape *bool    `json:"previous_auto_scrape,omitempty"`
	ScrapeNow          bool     `json:"scrape_now,omitempty"`
}

// Use the same endpoint and library identity for the whole transaction.
// A port change, service restart or stale callback must never redirect a PUT.
func (m *Manager) Folders(ctx context.Context, target FolderTarget, update *FolderUpdate) (LibraryFolders, error) {
	var result LibraryFolders
	base := m.BaseURL()
	if base != fmt.Sprintf("http://127.0.0.1:%d", target.Port) || !config.ValidUUID(target.ID) {
		return result, errors.New("AVM 片匣地址或身份已更改")
	}
	url := base + "/api/desktop/folders"
	if target.Photos {
		if target.Library {
			return result, errors.New("图片文件夹不能作为扫描任务")
		}
		url = base + "/api/desktop/photo-folders"
	}
	if target.Library {
		url = base + "/api/desktop/library-folders"
	} else if update != nil && (update.Rescan || update.MinSizeMB != nil || update.PreviousMinSizeMB != nil ||
		update.ScrapeNow || update.AutoScrape != nil || update.PreviousAutoScrape != nil) {
		return result, errors.New("PC 文件夹不支持 AVM 片匣扫描")
	}
	method := http.MethodGet
	var body io.Reader
	if update != nil {
		if update.LibraryID != target.ID || update.Previous == nil || update.Paths == nil {
			return result, errors.New("文件夹配置无效")
		}
		raw, err := json.Marshal(update)
		if err != nil {
			return result, err
		}
		method, body = http.MethodPut, bytes.NewReader(raw)
	}
	req, err := http.NewRequestWithContext(ctx, method, url, body)
	if err != nil {
		return result, err
	}
	if update != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := m.http.Do(req)
	if err != nil {
		return result, fmt.Errorf("无法连接 AVM 片匣：%w", err)
	}
	defer resp.Body.Close()
	decoder := json.NewDecoder(io.LimitReader(resp.Body, 2<<20))
	if resp.StatusCode != http.StatusOK {
		var e struct {
			Detail string `json:"detail"`
		}
		_ = decoder.Decode(&e)
		switch resp.StatusCode {
		case http.StatusNotFound, http.StatusMethodNotAllowed:
			return result, errors.New("当前服务不支持文件夹管理，请更新并重启服务")
		case http.StatusConflict:
			if !target.Library {
				return result, errors.New("PC 文件夹已变更，请重试")
			}
			return result, errors.New("AVM 片匣任务正在执行或设置已变更，请稍后重试")
		}
		if e.Detail != "" {
			return result, errors.New(e.Detail)
		}
		return result, fmt.Errorf("文件夹请求失败（HTTP %d）", resp.StatusCode)
	}
	if err := decoder.Decode(&result); err != nil || result.LibraryID != target.ID || result.Paths == nil {
		return LibraryFolders{}, errors.New("AVM 片匣身份不匹配或文件夹列表无效")
	}
	return result, nil
}
