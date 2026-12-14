package uiapp

import "github.com/egoist/mygo/ui"

func makeSVG(shapes string) *ui.SVG {
	return ui.MustParseSVG([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">` + shapes + `</svg>`))
}

var (
	// Primary Dock icons (clean Lucide-grade minimalism)
	iconCache = makeSVG(`<path d="M12 3 3 7.5 12 12l9-4.5L12 3z"/><path d="M3 12l9 4.5 9-4.5"/><path d="M3 16.5 12 21l9-4.5"/>`)
	iconModel = makeSVG(`<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><path d="M12 12v9"/><path d="m12 12 8.5-4.9"/><path d="M12 12 3.5 7.1"/>`)
	iconAvm   = makeSVG(`<rect x="1.5" y="4.5" width="21" height="15" rx="3.5"/><path d="M4.8 15.5V8.5h2.2a1.75 1.75 0 0 1 0 3.5H4.8m2.1 0 1.8 3.5"/><path d="M11.3 9.7 12.4 8.5v7"/><circle cx="17.1" cy="10.2" r="1.65"/><circle cx="17.1" cy="13.75" r="1.85"/>`)
	iconApk   = makeSVG(`<path d="M12 3v12"/><path d="m7.5 10.5 4.5 4.5 4.5-4.5"/><path d="M4 18.5v1A1.5 1.5 0 0 0 5.5 21h13a1.5 1.5 0 0 0 1.5-1.5v-1"/>`)
	iconSync  = makeSVG(`<path d="M4 12h15"/><path d="m14 6 6 6-6 6"/><circle cx="4" cy="12" r="1.5"/>`)
	iconGear  = makeSVG(`<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>`)

	// Utility icons
	iconQuest    = makeSVG(`<rect x="2.5" y="7" width="19" height="10" rx="4.5"/><circle cx="8.5" cy="12" r="2"/><circle cx="15.5" cy="12" r="2"/>`)
	iconPower    = makeSVG(`<path d="M12 3v8"/><path d="M18.36 6.64a9 9 0 1 1-12.73 0"/>`)
	iconPin      = makeSVG(`<path d="M12 17v5"/><path d="M9 11V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v6l2 2v1H7v-1l2-2z"/>`)
	iconTrash    = makeSVG(`<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>`)
	iconZap      = makeSVG(`<path d="M13 2 4 14h7l-1 8 10-12h-7l0-8z"/>`)
	iconShield   = makeSVG(`<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>`)
	iconRefresh  = makeSVG(`<path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/>`)
	iconFolder   = makeSVG(`<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>`)
	iconQR       = makeSVG(`<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3z"/><path d="M18 18h3v3h-3z"/><path d="M14 20h2"/>`)
	iconExternal = makeSVG(`<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>`)
	iconPC       = makeSVG(`<rect x="3" y="4" width="18" height="12" rx="2.5"/><path d="M8 20h8"/><path d="M12 16v4"/>`)
	iconCloud    = makeSVG(`<path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/>`)
	iconPlus     = makeSVG(`<path d="M12 5v14"/><path d="M5 12h14"/>`)
	iconCheck    = makeSVG(`<path d="m5 12.5 4.5 4.5L19 7.5"/>`)
	iconStop     = makeSVG(`<rect x="6" y="6" width="12" height="12" rx="2"/>`)
	iconSun      = makeSVG(`<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>`)
	iconMoon     = makeSVG(`<path d="M20 15.5A8.5 8.5 0 0 1 8.5 4a8.5 8.5 0 1 0 11.5 11.5z"/>`)
	iconMin      = makeSVG(`<path d="M5 12h14"/>`)
	iconMax      = makeSVG(`<rect x="5" y="5" width="14" height="14" rx="2"/>`)
	iconClose    = makeSVG(`<path d="M6 6l12 12"/><path d="M18 6 6 18"/>`)

	// Rich multi-tone solid visual anchors (rendered via ui.Image)
	svgFolderVideo = ui.MustParseSVG([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 28"><path fill="#ffd36b" d="M2.5 5.5A3 3 0 0 1 5.5 2.5h5.8l2.5 2.7h12.7a3 3 0 0 1 3 3v14.3a3 3 0 0 1-3 3h-21a3 3 0 0 1-3-3z"/><path fill="#ffbf2f" d="M2.5 9.2h27v13.3a3 3 0 0 1-3 3h-21a3 3 0 0 1-3-3z"/><path fill="#e39c0e" opacity="0.55" d="M13.4 13.8v6.8a.9.9 0 0 0 1.38.76l5.45-3.4a.9.9 0 0 0 0-1.52l-5.45-3.4a.9.9 0 0 0-1.38.76z"/></svg>`))
	svgFolderPhoto = ui.MustParseSVG([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 28"><path fill="#ffd36b" d="M2.5 5.5A3 3 0 0 1 5.5 2.5h5.8l2.5 2.7h12.7a3 3 0 0 1 3 3v14.3a3 3 0 0 1-3 3h-21a3 3 0 0 1-3-3z"/><path fill="#ffbf2f" d="M2.5 9.2h27v13.3a3 3 0 0 1-3 3h-21a3 3 0 0 1-3-3z"/><circle cx="12.2" cy="14.5" r="1.5" fill="#e39c0e" opacity="0.6"/><path fill="#e39c0e" opacity="0.55" d="M9.6 21.4h12.8l-3.7-4.8a.8.8 0 0 0-1.26-.02l-2.3 2.8-1.55-1.7a.8.8 0 0 0-1.22.05z"/></svg>`))
	svgComputerSolid = ui.MustParseSVG([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 52"><rect x="4" y="4" width="56" height="34" rx="5" fill="#1d1d1f"/><rect x="9" y="9" width="46" height="24" rx="2.5" fill="#4a90e2"/><rect x="27" y="38" width="10" height="5" fill="#2c2c2e"/><rect x="20" y="43" width="24" height="5" rx="2.5" fill="#1d1d1f"/></svg>`))
	svgHeadsetSolid  = ui.MustParseSVG([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 42"><rect x="2" y="6" width="60" height="30" rx="13" fill="#1d1d1f"/><rect x="6" y="10" width="52" height="22" rx="10" fill="#272729"/><circle cx="21" cy="21" r="6.5" fill="#3f3f44"/><circle cx="43" cy="21" r="6.5" fill="#3f3f44"/><circle cx="21" cy="21" r="2.6" fill="#1d1d1f"/><circle cx="43" cy="21" r="2.6" fill="#1d1d1f"/></svg>`))
	svgHeadsetMuted  = ui.MustParseSVG([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 42"><rect x="2" y="6" width="60" height="30" rx="13" fill="#b4b6be"/><rect x="6" y="10" width="52" height="22" rx="10" fill="#c3c5cd"/><circle cx="21" cy="21" r="6.5" fill="#9ea1aa"/><circle cx="43" cy="21" r="6.5" fill="#9ea1aa"/></svg>`))
	svgWifiBlue      = ui.MustParseSVG([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 34" fill="none" stroke="#0071e3" stroke-width="3.6" stroke-linecap="round"><path d="M5 12.5a24 24 0 0 1 34 0"/><path d="M11.5 19a15 15 0 0 1 21 0"/><path d="M18 25.5a6 6 0 0 1 8 0"/><circle cx="22" cy="30.5" r="2" fill="#0071e3" stroke="none"/></svg>`))
	svgCheckCircle   = ui.MustParseSVG([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 28 28"><circle cx="14" cy="14" r="12.5" fill="#28a048"/><path d="M8.8 14.3 12.3 17.8 19.4 10.7" fill="none" stroke="#ffffff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`))
)
