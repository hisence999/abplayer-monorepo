"""Exercise the actual Java image admission and tag handoff with a delayed ImageReader."""
from pathlib import Path
import subprocess


def check_frames(editor: Path, build: Path):
    src = Path(__file__).resolve().parents[3] / "Assets/Plugins/Android"
    jdk = editor / "PlaybackEngines/AndroidPlayer/OpenJDK/bin"
    # Isolate PlayerAPI's resource table from the Media3 player and Unity JNI.
    api = (src / "PlayerAPI.java").read_text(encoding="utf-8")
    table = api[api.index("private volatile boolean disposed;"):api.index("private static final long VIDEO_CACHE_MAX_BYTES")]
    frames = (src / "HardwareFrames.java").read_text(encoding="utf-8")
    frames = frames[frames.index("final class HardwareFrames"):]
    case = build / "ImageTest.java"
    case.write_text("""
import java.util.*;
import java.util.concurrent.atomic.*;
import java.time.Duration;
import java.io.IOException;
class PlayerAPI {
    static final Queue<Integer> ids = new ArrayDeque<>();
    boolean SendHardwareBufferToNative(HardwareBuffer buffer, int id, boolean scene) {
        assert buffer.serial == expected;
        ids.add(id);
        return true;
    }
    static int expected;
""" + table + "}\n" + frames + """
class android {
    static class util { static class Log {
        static void i(String t, String s) {}
        static void e(String t, String s, Exception e) { throw new AssertionError(e); }
    }}
    static class os { static class Process { static int THREAD_PRIORITY_DEFAULT; }}
}
class Build { static class VERSION { static int SDK_INT=33; }}
class VideoOutput { static class Input {
    boolean live=true;
    long picoFlatSeq;
    String tag(String s) { return s; }
}}
class PixelFormat { static int RGBA_8888; }
class HardwareBuffer {
    static long USAGE_GPU_SAMPLED_IMAGE;
    int serial;
    boolean closed;
    void close() { assert !closed; closed=true; }
}
class HandlerThread {
    HandlerThread(String name,int priority) {}
    void start() {}
    int getLooper() { return 0; }
    void quitSafely() {}
}
class Handler {
    Handler(int loop) {}
    void post(Runnable call) { call.run(); }
}
class Surface {}
class SyncFence implements AutoCloseable {
    static Runnable whileWaiting;
    boolean isValid() { return true; }
    boolean await(Duration time) throws IOException {
        if (whileWaiting != null) { Runnable r=whileWaiting; whileWaiting=null; r.run(); }
        return true;
    }
    public void close() {}
}
class Image {
    HardwareBuffer buffer=new HardwareBuffer();
    SyncFence getFence() { return new SyncFence(); }
    HardwareBuffer getHardwareBuffer() { return buffer; }
    boolean closed;
    void close() { assert !closed; closed=true; }
}
class ImageReader {
    static ImageReader last;
    java.util.function.Consumer<ImageReader> onReady;
    Image image;
    boolean closed;
    static ImageReader newInstance(int w,int h,int f,int m,long flags) { return last=new ImageReader(); }
    void setOnImageAvailableListener(java.util.function.Consumer<ImageReader> call, Handler h) { onReady=call; }
    Surface getSurface() { return null; }
    Image acquireNextImage() { return image; }
    void deliver(int serial) {
        image=new Image();
        PlayerAPI.expected=image.buffer.serial=serial;
        onReady.accept(this);
    }
    void close() { assert !closed; closed=true; }
}
class ImageTest {
    static VideoOutput.Input input=new VideoOutput.Input();
    static HardwareFrames queue=new HardwareFrames(new PlayerAPI(),new Handler(0),128,64,3);
    static ImageReader reader=ImageReader.last;
    static int callback;
    static boolean draw(int n,int gen,int layout) {
        return queue.begin(input,n,n*17,gen,false,true,true,0,0,layout,()->callback=n);
    }
    static int consume(int n) {
        int id=PlayerAPI.ids.remove();
        assert PlayerAPI.ConsumeTextureTag(id).equals(n+","+(n*17)+",7,0,0,-1,-1,1");
        assert PlayerAPI.ConsumeTextureTag(id).isEmpty();
        return id;
    }
    public static void main(String[] args) {
        assert queue.sceneDelayMs(input,7,5500000L)==0;
        assert draw(1,7,1);
        assert queue.sceneDelayMs(input,7,5500000L)==3;
        assert queue.sceneDelayMs(input,7,2250000L)==2;
        assert queue.sceneDelayMs(input,7,999999L)==0;
        assert queue.sceneDelayMs(input,8,5500000L)==0;
        assert queue.sceneDelayMs(new VideoOutput.Input(),7,5500000L)==0;
        assert !draw(1,7,1) && !draw(2,8,1) && !draw(2,7,0) && !draw(2,7,-1);
        assert !draw(2,7,1) && !draw(3,7,1);
        queue.cancelDraw();
        assert draw(1,7,1);
        SyncFence.whileWaiting=()->{
            assert queue.sceneDelayMs(input,7,5500000L)==0;
            assert draw(3,7,1) && !draw(4,7,1);
        };
        reader.deliver(1);
        assert callback==1 && !draw(4,7,1);
        int a=consume(1);
        SyncFence.whileWaiting=()->{ assert draw(4,7,1); };
        reader.deliver(3);
        int b=consume(3);
        assert !draw(5,7,1); // Three images held or reserved.
        PlayerAPI.releaseSpecificResource(a);
        assert !draw(5,7,1);
        reader.deliver(4);
        assert draw(5,7,1);
        queue.cancelDraw(); // Earlier image already published.
        PlayerAPI.releaseSpecificResource(b);
        PlayerAPI.releaseSpecificResource(consume(4));
        for (int i=6;i<1006;i+=2) {
            assert draw(i,7,1) && !draw(i+1,7,1);
            reader.deliver(i);
            assert draw(i+1,7,1);
            reader.deliver(i+1);
            assert callback==i+1 && !draw(i+2,7,1);
            PlayerAPI.releaseSpecificResource(consume(i));
            PlayerAPI.releaseSpecificResource(consume(i+1));
        }
        assert draw(1006,7,-1) && !draw(1007,7,-1) && !draw(1007,7,1);
        assert queue.sceneDelayMs(input,7,5500000L)==0;
        queue.cancelDraw();
        assert draw(1007,7,0) && queue.sceneDelayMs(input,7,5500000L)==0;
        queue.cancelDraw();
        assert draw(1008,7,1);
        reader.deliver(1008);
        assert draw(1009,7,1);
        queue.close();
        assert queue.sceneDelayMs(input,7,5500000L)==0;
        assert !reader.closed && !draw(1010,7,1);
        PlayerAPI.releaseSpecificResource(consume(1008));
        assert reader.closed && PlayerAPI.ids.isEmpty() && callback==1008;
        System.out.println("PASS Java scene FIFO, 1000 frames, bounded delay, fence overlap, rollback, generation and reader retirement");
    }
}
""", encoding="utf-8")
    subprocess.run([jdk / "javac", "-encoding", "UTF-8", case], cwd=build, check=True)
    subprocess.run([jdk / "java", "-ea", "-cp", build, "ImageTest"], cwd=build, check=True)
