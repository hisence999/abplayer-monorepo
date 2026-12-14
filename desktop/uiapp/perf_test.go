package uiapp

import (
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/spatial"
)

func queueFixture(n int) *App {
	a := newMockVisualApp()
	a.tab = TabCache
	items := make([]spatial.Item, n)
	for i := range items {
		items[i] = a.queue.items[i%len(a.queue.items)]
		items[i].ID = fmt.Sprintf("job-%d", i)
		items[i].Title = fmt.Sprintf("片段 %d", i)
	}
	a.applyItemsLocked(spatial.ItemsResponse{Items: items, Cache: a.spatialCache})
	return a
}

// Force the same complete 960x650 redraw on every iteration, independently
// of the animation timer and whether the OS would have requested a frame.
func BenchmarkCacheFrame(b *testing.B) {
	for _, n := range []int{18, 180, 1800} {
		b.Run(fmt.Sprint(n), func(b *testing.B) {
			a := queueFixture(n)
			tester := ui.NewTester(a.View(), 960, 650)
			tester.Advance(80 * time.Millisecond)
			b.ReportAllocs()
			for b.Loop() {
				tester.Frame()
			}
		})
	}
}

func TestVirtualQueueScrollAndFilter(t *testing.T) {
	a := queueFixture(180)
	t.Cleanup(a.Shutdown)
	tester := ui.NewTester(a.View(), 960, 650)
	assertWindow := func(title string) {
		t.Helper()
		tester.Frame() // the first layout measures variable-height rows
		var rows int
		for _, text := range tester.Texts() {
			if strings.HasPrefix(text, "片段 ") {
				rows++
			}
		}
		if _, ok := tester.Find(title); !ok || rows == 0 || rows > 12 {
			first, last := a.queueLists[a.cacheFilter].Visible()
			t.Fatalf("expected %q in the visible window, got %d rows, visible %d..%d", title, rows, first, last)
		}
	}
	assertWindow("片段 0")
	if tester.HasText("片段 179") {
		t.Fatal("built an offscreen row")
	}
	tester.Scroll(500, 480, 0, 25000)
	tester.Advance(500 * time.Millisecond)
	assertWindow("片段 179")
	if _, ok := tester.Find("片段 0"); ok {
		t.Fatal("kept the first row after scrolling")
	}
	if err := tester.Click("转换 60"); err != nil {
		t.Fatal(err)
	}
	assertWindow("片段 0")
	if _, ok := tester.Find("片段 1"); ok {
		t.Fatal("prewarmed item appeared in conversion filter")
	}
	if err := tester.Click("固定缓存 120"); err != nil {
		t.Fatal(err)
	}
	assertWindow("片段 2")
	if _, ok := tester.Find("片段 1"); ok {
		t.Fatal("unpinned item appeared in pinned filter")
	}
}

func TestIdleAndBackgroundStopDecorativeFrames(t *testing.T) {
	a := newPairingTestApp(t)
	a.queue = snapshotQueue([]spatial.Item{{ID: "done", Status: "ready_full"}, {ID: "parked", Status: "ready_partial", Metrics: spatial.JobMetrics{Stage: "prewarmed_idle"}}})
	for _, tab := range []NavTab{TabSpatial, TabAvm, TabCache} {
		a.tab = tab
		frames := 0
		tester := ui.NewTester(func(c *ui.Context) { frames++; a.renderRoot(c) }, 960, 650)
		idle := func(label string) {
			t.Helper()
			tester.Advance(time.Second)
			frames = 0
			tester.Advance(2 * time.Second)
			if frames != 0 {
				t.Fatalf("%s tab=%d: %d scheduled frames", label, tab, frames)
			}
		}
		idle("online and idle")
		if tab == TabAvm {
			continue
		}
		parked := a.queue
		a.queue = snapshotQueue([]spatial.Item{{ID: "active", Status: "buffering", Metrics: spatial.JobMetrics{Stage: "rendering"}}})
		tester.Frame()
		frames = 0
		tester.Advance(time.Second)
		if frames < 10 {
			t.Fatalf("active conversion stopped animating: %d", frames)
		}
		tester.SetWindowActive(false)
		idle("inactive window")
		if !a.background {
			t.Fatal("pollers did not enter low frequency mode")
		}
		tester.SetWindowActive(true)
		tester.SetWindowHidden(true)
		idle("hidden window")
		tester.SetWindowHidden(false)
		if a.background {
			t.Fatal("foreground cadence was not restored")
		}
		a.queue = parked
	}
}
