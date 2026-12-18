#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Oculus.Interaction;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.XR;

namespace ABPlayer
{
    public sealed partial class XrReplay
    {
        SharedOVROverlayCanvas tracedCanvas;
        readonly Dictionary<string, int> eyePaths = new();
        int traceFrames, staleEyeFrames, wrongSizeFrames, textureChanges, firstTexture;
        bool trackingTagClick;
        float minExtent, maxExtent, minViewport, maxViewport;

        // Compare a stationary chart while real Interaction SDK pointer events land on other cards.
        IEnumerator PanelSweep(CatalogHomeView home)
        {
            var panel = placement.panel;
            var shared = panel.GetComponent<SharedOVROverlayCanvas>();
            var all = home.State.Items.ToList();
            var rows = all.Where(r => r.MovieId > 0).OrderBy(r => r.MovieId).ToArray();
            Vector3 originalScale = panel.localScale;
            Pose originalPose = new Pose(panel.position, panel.rotation);
            GameObject marker = null;
            try
            {
                originalPose = new Pose(panel.position, panel.rotation);
                Require(panel.parent == null && !shared.DrawsInWorld && shared.Overlay && !shared.Overlay.hidden, "AVM grid did not enter world-rooted compositor overlay");
                panel.localScale = originalScale * 4f;
                yield return Frames(20);
                float drift = Vector3.Distance(originalPose.position, panel.position);
                Record("fourfold-world-locked", new { drift, angleDrift = Quaternion.Angle(originalPose.rotation, panel.rotation) });
                Require(drift < .001f && panel.parent == null, "resizing moved or reparented the world-rooted panel");
                panel.localScale = originalScale;
                for (int group = 0; group < 2; group++)
                {
                    home.State.Items.Clear(); home.State.Items.AddRange(rows.Skip(6 * group).Take(6));
                    home.Grid.totalCount=home.State.Items.Count; home.Grid.RefillCells();
                    var content = home.Grid.m_Content;
                    yield return Until("sweep-posters-" + group, () => content.childCount == 6 &&
                        content.GetComponentsInChildren<CatalogCard>().All(c => c.Cover.texture && c.Cover.texture.width == 480));
                    var cards = Enumerable.Range(0, 6).Select(i => content.GetChild(i).GetComponent<CatalogCard>()).ToArray();
                    var probes = cards.Select(c => c.GetComponentInChildren<Button>().gameObject.AddComponent<ReplayProbe>()).ToArray();
                    yield return Frames(15);
                    try
                    {
                        for (int pass = 0; pass < 2; pass++)
                        {
                            var photographed = new HashSet<int>();
                            yield return AimAway(false);
                            yield return Frames(12);
                            yield return SweepCheckpoint($"chart-{group}-{pass}-away");
                            foreach (int column in new[] {0, 2, 5, 2, 5})
                            {
                                var rect = cards[column].Cover.rectTransform;
                                var probe = probes[column];
                                int enters = probe.entered;
                                Vector3 begin = input.Target;
                                float u = pass == 0 ? .5f : .72f;
                                Vector3 target = rect.TransformPoint(new Vector2(Mathf.Lerp(rect.rect.xMin, rect.rect.xMax, u), rect.rect.center.y));
                                for (int step = 1; step <= 6; step++) { input.Target = Vector3.Lerp(begin, target, step / 6f); yield return null; }
                                yield return Until("sweep-hit-" + column, () => probe.entered > enters && input.Ray.CollisionInfo.HasValue && AimSettled());
                                var paths = new HashSet<string>();
                                Vector3 center = panel.localPosition;
                                float maxCenterShift = 0;
                                for (int frame = 0; frame < 18; frame++)
                                {
                                    paths.Add(shared.LastEyePath);
                                    maxCenterShift = Mathf.Max(maxCenterShift, (center - panel.localPosition).magnitude);
                                    yield return null;
                                }
                                Record("stationary-chart", new { group, pass, column, card = cards[column].Media.Title,
                                    entries = probe.entered, paths, maxCenterShift,
                                    worldRooted = panel.parent == null, scroll = content.anchoredPosition.y });
                                Require(maxCenterShift < .001f && panel.parent == null, "hover changed the library pose");
                                // One full-resolution OS image per distinct position and pass.
                                if (photographed.Add(column))
                                    yield return SweepCheckpoint($"chart-{group}-{pass}-{column}");
                            }
                            var corner = FindObjectsByType<SizeController>(FindObjectsSortMode.None).First(c => c.horizontalSide == SizeController.HorizontalSide.Right);
                            var surface = corner.sizeControllerInteractable.GetComponent<RayInteractable>();
                            var box = surface.GetComponentInChildren<BoxCollider>();
                            var reference = cards[1].Cover.rectTransform;
                            var before = panel.InverseTransformPoint(reference.TransformPoint(reference.rect.center));
                            input.Target = box.transform.TransformPoint(box.center);
                            yield return Until("sweep-size-handle", () => input.Ray.Interactable == surface && AimSettled());
                            yield return Frames(30);
                            var after = panel.InverseTransformPoint(reference.TransformPoint(reference.rect.center));
                            Record("chart-handle", new { group, pass, chartShift = (after-before).magnitude });
                            Require((after-before).magnitude < .001f && panel.parent == null, "handle changed the chart pose");
                            yield return SweepCheckpoint($"chart-{group}-{pass}-handle");
                        }
                    }
                    finally { foreach (var probe in probes) Destroy(probe); }
                }
                yield return AimAway(false);
                // Translate an anchored panel through the same set of relative head distances on the device.
                // The SDK still supplies the two real eye poses and the native anchor throughout.
                var cam = eye.GetComponent<Camera>();
                var chartCanvas = home.Grid.GetComponentInParent<Canvas>().rootCanvas;
                marker = new GameObject("Room test mark", typeof(RectTransform), typeof(CanvasRenderer), typeof(Image));
                var mark = (RectTransform)marker.transform;
                mark.SetParent(chartCanvas.transform, false);
                mark.sizeDelta = new Vector2(22f, 22f);
                mark.position = panel.position;
                var markImage = marker.GetComponent<Image>();
                markImage.color = new Color(0f, 1f, .13f);
                markImage.raycastTarget = false;
                foreach (float size in new[] {1f, 4f})
                {
                    panel.localScale = originalScale * size;
                    foreach (float distance in new[] {2f, .55f, .39f, .2f, .08f, -.3f})
                    {
                        panel.SetPositionAndRotation(eye.position + eye.forward * Mathf.Abs(distance),
                            distance > 0f ? eye.rotation : eye.rotation * Quaternion.Euler(0, 180, 0));
                        yield return Frames(5);
                        var layer = shared.Overlay;
                        var actual = shared.CapturedUI && layer ? layer.transform.position : panel.position;
                        float planeOffset = Vector3.Dot(actual - panel.position, panel.forward);
                        float eyeError = 0f;
                        foreach (var side in new[] {Camera.MonoOrStereoscopicEye.Left, Camera.MonoOrStereoscopicEye.Right})
                        {
                            var realPlane = cam.WorldToViewportPoint(panel.position, side);
                            var picture = cam.WorldToViewportPoint(panel.position + panel.forward * planeOffset, side);
                            eyeError = Mathf.Max(eyeError, Mathf.Abs(realPlane.x - picture.x));
                        }
                        Record("room-panel-depth", new { size, distance, planeOffset, eyeError, path = shared.LastEyePath,
                            captured = (bool)shared.CapturedUI, worldRooted = panel.parent == null });
                        Require(panel.parent == null, "panel was reparented during size/distance sweep");
                        if (SharedOVROverlayCanvas.XrActive)
                            Require(!shared.DrawsInWorld && layer && (distance >= .04f ? !layer.hidden : layer.hidden),
                                "approach or crossing switched the library renderer unexpectedly");
                        string sideName = distance > 0 ? Mathf.RoundToInt(distance * 100).ToString() : "back";
                        yield return SweepCheckpoint($"depth-{(int)size}-{sideName}");
                    }
                }
            }
            finally
            {
                if (marker) Destroy(marker);
                panel.localScale = originalScale;
                panel.SetPositionAndRotation(originalPose.position, originalPose.rotation);
                home.State.Items.Clear(); home.State.Items.AddRange(all); home.Grid.totalCount=all.Count;home.Grid.RefillCells();
            }
        }

        IEnumerator SweepCheckpoint(string name)
        {
            if (Application.platform != RuntimePlatform.Android) yield break;
            var checkpoint = Path.Combine(output, "checkpoint");
            File.WriteAllText(checkpoint + ".tmp", name);
            File.Move(checkpoint + ".tmp", checkpoint);
            yield return Until(name, () => File.Exists(Path.Combine(output, name + ".ack")), 20f);
            File.Delete(checkpoint);
        }

        void TraceUiFrame()
        {
            var rt = tracedCanvas.CapturedUI;
            traceFrames++;
            if (!rt || rt.width != tracedCanvas.textureResolution.x || rt.height != tracedCanvas.textureResolution.y) wrongSizeFrames++;
            if (rt && rt.GetInstanceID() != firstTexture) textureChanges++;
            if (trackingTagClick && tracedCanvas.CaptureCamera)
            {
                float height = tracedCanvas.CaptureCamera.orthographicSize;
                minExtent = Mathf.Min(minExtent, height);
                maxExtent = Mathf.Max(maxExtent, height);
                if (SharedOVROverlayCanvas.XrActive)
                {
                    float scale = XRSettings.renderViewportScale;
                    minViewport = Mathf.Min(minViewport, scale);
                    maxViewport = Mathf.Max(maxViewport, scale);
                }
            }
            if (tracedCanvas.LastEyeFrame < 0 && !SharedOVROverlayCanvas.XrActive) return;
            if (Time.frameCount - tracedCanvas.LastEyeFrame > 1) staleEyeFrames++;
            string path = tracedCanvas.LastEyePath;
            eyePaths.TryGetValue(path, out int count);
            eyePaths[path] = count + 1;
        }

        IEnumerator CatalogPresentation(CatalogHomeView home)
        {
            var canvas=placement.panel.GetComponent<SharedOVROverlayCanvas>();
            Button Tag()=>CatalogButton("热门");
            var corner = FindObjectsByType<SizeController>(FindObjectsSortMode.None)
                .First(c => c.horizontalSide == SizeController.HorizontalSide.Right);
            var center = corner.positionController.GetComponent<FillAnimationComponent>().targetImage;
            var ray = corner.sizeControllerInteractable.GetComponent<RayInteractable>();
            var box = ray.GetComponentInChildren<BoxCollider>(true);
            Color32[] referenceBar = null, referenceCard = null;
            canvas.previewCapture = true;
            try
            {
                yield return Until("shared-ui-ready", () => canvas.CapturedUI && canvas.CaptureCamera && canvas.SurfaceMaterial);
                CheckEdgeMask(canvas.SurfaceMaterial);
                firstTexture = canvas.CapturedUI.GetInstanceID();
                traceFrames = wrongSizeFrames = staleEyeFrames = textureChanges = 0;
                eyePaths.Clear();
                tracedCanvas = canvas;
                foreach (string state in new[] { "default", "selected", "cleared", "empty" })
                {
                    bool empty = state == "empty";
                    if (empty) yield return Click(CatalogButton("我的"), "open-personal");
                    var target = CatalogButton(empty ? "头显本地收藏" : state=="selected" ? "热门" : "推荐");
                    if(state!="default")
                    {
                        minExtent=maxExtent=canvas.CaptureCamera.orthographicSize;
                        minViewport=maxViewport=SharedOVROverlayCanvas.XrActive ? XRSettings.renderViewportScale : 0f;
                        trackingTagClick=true;
                        yield return Click(target,state+"-category",state=="selected"?()=>TagTopEdge(canvas,target.image,"pressed"):null);
                        yield return Until("catalog-layout",()=>home.State.Loaded);
                    }
                    Require(home.State.Tab==(empty?"favorites":state=="selected"?"popular":"recommend"),"category selection");
                    yield return AimAway(false);
                    yield return CaptureStep("tags-" + state);
                    if (!empty) yield return TagTopEdge(canvas, Tag().image, state);
                    if (state == "selected")
                    {
                        var rect = Tag().image.rectTransform;
                        var rest = rect.localPosition;
                        var camera = canvas.CaptureCamera;
                        var texel = rect.parent.InverseTransformVector((camera.transform.up + camera.transform.right) *
                            (2f * camera.orthographicSize / canvas.CapturedUI.height));
                        try
                        {
                            for (int phase = 1; phase <= 3; phase++)
                            {
                                var samplePosition = rest + texel * (phase / 4f);
                                rect.localPosition = samplePosition;
                                yield return TagTopEdge(canvas, Tag().image, "selected-" + phase);
                                Require((rect.localPosition - samplePosition).magnitude < texel.magnitude * .05f,
                                    "layout overwrote the tag subpixel offset");
                            }
                        }
                        finally { rect.localPosition = rest; }
                    }
                    if (trackingTagClick)
                    {
                        trackingTagClick = false;
                        Record("tag-click-sampling-" + state, new { minExtent, maxExtent, minViewport, maxViewport });
                        Require(maxExtent-minExtent <= minExtent*.002f && maxViewport-minViewport <= .002f,
                            "pixel density changed during the tag click on " + state);
                    }
                    float overlap = 0;
                    void SampleHandoff() => overlap = Mathf.Max(overlap, Mathf.Min(center.fillAmount, corner.sizeControllerBarImage.fillAmount));
                    yield return Until("show-resize-" + state, () =>
                    {
                        input.Target = box.transform.TransformPoint(box.center);
                        SampleHandoff();
                        return input.Ray.Interactable == ray && corner.sizeControllerBarImage.fillAmount >= .999f &&
                               center.fillAmount <= .001f;
                    });
                    yield return Frames(4);
                    if (state == "default") yield return CheckPartialFill(canvas, corner);
                    var barPixels = ReadUiCrop(canvas, corner.sizeControllerBarImage.rectTransform, "resize-" + state, true);
                    Color32[] cardPixels = null;
                    if (empty) Require(home.State.Items.Count == 0, "empty category contains results");
                    else
                    {
                        var card=home.VisibleCards.First(c=>c.Media.Uri.EndsWith("/plain"));
                        yield return Until("fixture-cover-"+state,()=>card.Cover.texture && card.Cover.texture.width==320);
                        cardPixels=ReadUiCrop(canvas,card.Cover.rectTransform,"card-"+state,false);
                    }
                    if (captureHeadset) yield return CaptureStep("resize-visible-" + state);
                    referenceBar ??= barPixels;
                    referenceCard ??= cardPixels;
                    double barError = PixelError(referenceBar, barPixels);
                    double? cardError = cardPixels == null ? null : PixelError(referenceCard, cardPixels);
                    Record("ui-edges-" + state, new { pixels = canvas.CapturedUI.width + "x" + canvas.CapturedUI.height,
                        orthoSize = canvas.CaptureCamera.orthographicSize, barPixels = barPixels.Length, cardPixels = cardPixels?.Length,
                        barMeanByteDifference = barError, cardMeanByteDifference = cardError, centerFill = center.fillAmount,
                        cornerFill = corner.sizeControllerBarImage.fillAmount, eyeWidth = XRSettings.eyeTextureWidth, eyeHeight = XRSettings.eyeTextureHeight });
                    Require(barError < 2 && (!cardError.HasValue || cardError.Value < 2), "unchanged UI sample shifted or blurred on " + state);
                    yield return AimAway(false);
                    yield return Until("restore-bottom-" + state, () =>
                    {
                        SampleHandoff();
                        return center.fillAmount >= .999f && corner.sizeControllerBarImage.fillAmount <= .001f;
                    });
                    Record("handle-handoff-" + state, new { maxSimultaneousFill = overlap, centerFill = center.fillAmount, cornerFill = corner.sizeControllerBarImage.fillAmount });
                    Require(overlap < .08f, "center and corner stayed visible together during handle transfer");
                }
                tracedCanvas = null;
                Record("ui-sampling-frames", new { traceFrames, wrongSizeFrames, textureChanges, staleEyeFrames, eyePaths });
                Require(traceFrames > 0 && wrongSizeFrames == 0 && textureChanges == 0, "shared UI changed render target during tag selection");
#if UNITY_ANDROID && !UNITY_EDITOR
                Require(staleEyeFrames == 0 && eyePaths.Count == 1 && eyePaths.ContainsKey("compositor"), "library changed its stereo presentation");
#endif
                yield return Click(CatalogButton("推荐"), "restore-recommendations");
            }
            finally
            {
                tracedCanvas = null;
                trackingTagClick = false;
                canvas.previewCapture = false;
            }
        }

        IEnumerator CheckPartialFill(SharedOVROverlayCanvas canvas, SizeController corner)
        {
            var fill = corner.GetComponent<FillAnimationComponent>();
            var image = fill.targetImage;
            var rect = image.rectTransform;
            var outputTexture = canvas.CapturedUI;
            var single = RenderTexture.GetTemporary(outputTexture.width, outputTexture.height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            try
            {
                Require(canvas.CaptureSamples >= 2, "UI capture lacks multisampling");
                var full = ReadUiCrop(canvas, rect, "edge-full", true);
                fill.SetFillInstant(.43f);
                yield return Frames(2);
                canvas.RenderSingleSampleReference(single);
                var raw = ReadUiCrop(canvas, rect, "edge-single", true, single);
                var resolved = ReadUiCrop(canvas, rect, "edge-resolved", true);
                int covered = 0;
                for (int i = 0; i < full.Length; i++)
                {
                    // Only count the interior of the opaque sprite where the moving radial cut crosses it.
                    if (full[i].r < 200) continue;
                    if ((raw[i].r < 10 || raw[i].r > 240) && resolved[i].r > 20 && resolved[i].r < 235) covered++;
                }
                Record("partial-fill-edge", new { samples = canvas.CaptureSamples, fractionalEdgePixels = covered,
                    eyeWidth = XRSettings.eyeTextureWidth, eyeHeight = XRSettings.eyeTextureHeight,
                    uiWidth = outputTexture.width, uiHeight = outputTexture.height });
                var displays = new List<XRDisplaySubsystem>();
                SubsystemManager.GetSubsystems(displays);
                foreach (var display in displays)
                {
                    if (!display.running) continue;
                    display.TryGetDisplayRefreshRate(out float refreshHz);
                    for (int i = 0; i < display.GetRenderPassCount(); i++)
                    {
                        display.GetRenderPass(i, out var pass);
                        var eyes = new List<object>();
                        for (int j = 0; j < pass.GetRenderParameterCount(); j++)
                        {
                            pass.GetRenderParameter(eye.GetComponent<Camera>(), j, out var param);
                            eyes.Add(new { param.textureArraySlice, viewport = param.viewport.ToString("F1") });
                        }
                        var surface = pass.renderTargetDesc;
                        var supported = OVRManager.display?.displayFrequenciesAvailable;
                        Record("xr-eye-target", new { refreshHz, supported, surface.width, surface.height, surface.volumeDepth, surface.msaaSamples, eyes });
                    }
                }
                Require(covered > 0, "partially filled resize edge has no measured subpixel coverage");
            }
            finally { fill.SetFillInstant(1); RenderTexture.ReleaseTemporary(single); }
            yield return Frames(2);
        }

        // On PICO the library is a memoryless MSAA attachment. The layer
        // samples its persistent resolve, but ReadPixels on the attachment
        // can read an empty tile. Sample the same resolve as the layer first.
        static void ReadUiPixels(RenderTexture source, Texture2D crop, Rect area)
        {
            var saved = RenderTexture.active;
            RenderTexture staging = null;
            try
            {
#if ABPLAYER_PICO && UNITY_ANDROID && !UNITY_EDITOR
                if (source.antiAliasing > 1 && !source.bindTextureMS)
                {
                    staging = RenderTexture.GetTemporary(source.width,source.height,0,source.graphicsFormat);
                    using var copy = new UnityEngine.Rendering.CommandBuffer();
                    copy.Blit(source,staging);
                    Graphics.ExecuteCommandBuffer(copy);
                }
#endif
                RenderTexture.active = staging ? staging : source;
                crop.ReadPixels(area,0,0,false);
            }
            finally
            {
                RenderTexture.active = saved;
                if (staging) RenderTexture.ReleaseTemporary(staging);
            }
        }

        IEnumerator TagTopEdge(SharedOVROverlayCanvas canvas, Image tag, string state)
        {
            // Compare the same tag edge and glass background at the same subpixel alignment in all three draws.
            var tint = tag.GetComponent<ButtonHoverColorEffect>();
            float end = Time.unscaledTime + Mathf.Max(.18f, tint ? tint.fadeDuration : 0f);
            while (Time.unscaledTime < end) yield return null;
            yield return Frames(2);
            var rt = canvas.CapturedUI;
            var world = new Vector3[4];
            tag.rectTransform.GetWorldCorners(world);
            var upperLeft = canvas.CaptureCamera.WorldToViewportPoint(world[1]);
            var upperRight = canvas.CaptureCamera.WorldToViewportPoint(world[2]);
            int left = Mathf.FloorToInt(upperLeft.x * rt.width) - 2;
            int right = Mathf.CeilToInt(upperRight.x * rt.width) + 2;
            int top = Mathf.CeilToInt(Mathf.Max(upperLeft.y, upperRight.y) * rt.height) + 3;
            var strip = new RectInt(left, top - 14, right-left, 14);
            Require(strip.x >= 0 && strip.y >= 0 && strip.xMax <= rt.width && strip.yMax <= rt.height && strip.width > 20, "tag top outside capture");
            var single = RenderTexture.GetTemporary(strip.width, strip.height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            const int scale = 8;
            var large = RenderTexture.GetTemporary(strip.width*scale, strip.height*scale, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            var active = RenderTexture.active;
            Color32[] Read(RenderTexture target, RectInt area, string file)
            {
                var data = new Texture2D(area.width, area.height, TextureFormat.RGBA32, false, true);
                try
                {
                    ReadUiPixels(target,data,new Rect(area.x,area.y,area.width,area.height));
                    data.Apply();
                    if (file != null) File.WriteAllBytes(Path.Combine(output, file + ".png"), data.EncodeToPNG());
                    return data.GetPixels32();
                }
                finally { Destroy(data); }
            }
            try
            {
                var actual = Read(rt, strip, "tag-top-" + state);
                canvas.RenderSingleSampleReference(single, strip);
                var before = Read(single, new RectInt(0,0,single.width,single.height), "tag-top-single-" + state);
                canvas.RenderSingleSampleReference(large, strip);
                var reference = Read(large,new RectInt(0,0,large.width,large.height),null);
                double[] baselineError = new double[3], currentError = new double[3];
                int[] count = new int[3];
                for (int y=0; y<strip.height; y++)
                for (int x=0; x<strip.width; x++)
                {
                    int region = x < strip.width/4 ? 0 : x >= strip.width*3/4 ? 2 : 1;
                    int index = y*strip.width+x;
                    double value = 0;
                    for (int j=0; j<scale; j++)
                    for (int k=0; k<scale; k++) value += reference[(scale*y+j)*large.width+scale*x+k].r;
                    value /= scale*scale;
                    baselineError[region] += Math.Abs(before[index].r-value);
                    currentError[region] += Math.Abs(actual[index].r-value);
                    count[region]++;
                }
                for (int i=0; i<3; i++) { baselineError[i] /= count[i]; currentError[i] /= count[i]; }
                Record("tag-white-top-" + state, new { width=strip.width, height=strip.height, samples=canvas.CaptureSamples,
                    singleSampleErrorLeftMiddleRight=baselineError, resolvedErrorLeftMiddleRight=currentError, tint=tag.color.ToString("F3") });
                if (state.StartsWith("selected", StringComparison.Ordinal))
                    Require(currentError[1] <= Mathf.Max(.8f, (float)baselineError[1] * .8f) &&
                        currentError.Sum() <= Math.Max(2.4, baselineError.Sum()), "selected tag top edge disagrees with oversampled reference");
            }
            finally { RenderTexture.active=active; RenderTexture.ReleaseTemporary(single); RenderTexture.ReleaseTemporary(large); }
        }

        Color32[] ReadUiCrop(SharedOVROverlayCanvas canvas, RectTransform graphic, string name, bool alpha, RenderTexture source = null)
        {
            var rt = source ? source : canvas.CapturedUI;
            var corners = new Vector3[4];
            graphic.GetWorldCorners(corners);
            var bounds = new Bounds(canvas.CaptureCamera.WorldToViewportPoint(corners[0]), Vector3.zero);
            foreach (var corner in corners) bounds.Encapsulate(canvas.CaptureCamera.WorldToViewportPoint(corner));
            int x = Mathf.RoundToInt(bounds.min.x * rt.width), y = Mathf.RoundToInt(bounds.min.y * rt.height);
            int w = Mathf.RoundToInt(bounds.size.x * rt.width), h = Mathf.RoundToInt(bounds.size.y * rt.height);
            Require(x >= 0 && y >= 0 && w > 3 && h > 3 && x+w <= rt.width && y+h <= rt.height, name + " outside UI capture");
            var crop = new Texture2D(w,h,TextureFormat.RGBA32,false,true);
            var saved = RenderTexture.active;
            try
            {
                ReadUiPixels(rt,crop,new Rect(x,y,w,h));
                var bytes = crop.GetPixels32();
                for (int i = 0; i < bytes.Length; i++)
                {
                    var p = bytes[i];
                    bytes[i] = alpha ? new Color32(p.a,p.a,p.a,255) : new Color32(p.r,p.g,p.b,255);
                }
                crop.SetPixels32(bytes);
                crop.Apply(false);
                File.WriteAllBytes(Path.Combine(output, name + ".png"), crop.EncodeToPNG());
                Require(bytes.Max(p => p.r) - bytes.Min(p => p.r) > 25, "blank UI crop " + name);
                return bytes;
            }
            finally { RenderTexture.active = saved; Destroy(crop); }
        }

        static double PixelError(Color32[] reference, Color32[] sample)
        {
            Require(reference.Length == sample.Length, "UI sample changed pixel density");
            long sum = 0;
            for (int i = 0; i < reference.Length; i++)
                sum += Math.Abs(reference[i].r - sample[i].r) + Math.Abs(reference[i].g - sample[i].g) + Math.Abs(reference[i].b - sample[i].b);
            return sum / (3.0 * sample.Length);
        }

        public void CheckEdgeMask(Material source)
        {
#if ABPLAYER_PICO
            Require(source.HasProperty("_ShowTexture") && source.GetInt("_ShowTexture") == 0, "PICO UI mask configuration");
#else
            Require(!source.IsKeywordEnabled("ALPHA_SQUARED") && source.GetInt("_AlphaWrite") == 0, "linear UI mask configuration");
#endif
            var material = new Material(source);
            var pixel = new Texture2D(1,1,TextureFormat.RGBA32,false,true);
            var sample = new Texture2D(1,1,TextureFormat.RGBA32,false,true);
            var rt = RenderTexture.GetTemporary(4,4,0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear);
            var saved = RenderTexture.active;
            try
            {
                pixel.SetPixel(0,0,new Color(.2f,.1f,.05f,.25f));
                pixel.Apply();
                Color Read(bool showTexture)
                {
#if ABPLAYER_PICO
                    // VenueUI uses this value both for premultiplied RGB and the source alpha blend factor.
                    material.SetInt("_ShowTexture", showTexture ? 1 : 0);
#else
                    material.color = showTexture ? Color.white : Color.black;
#endif
                    RenderTexture.active = rt;
                    GL.Clear(true,true,Color.white);
                    Graphics.Blit(pixel,rt,material,0);
                    RenderTexture.active = rt;
                    sample.ReadPixels(new Rect(1,1,1,1),0,0,false);
                    return sample.GetPixel(0,0);
                }
                Color mask = Read(false), fallback = Read(true);
                Record("shared-ui-edge-mask", new { shader = material.shader.name, storedAlpha = .25f,
                    mask = mask.ToString("F3"), fallback = fallback.ToString("F3") });
#if ABPLAYER_PICO
                bool Near(Color c, float r, float g, float b, float a) =>
                    Mathf.Abs(c.r-r)<.02f && Mathf.Abs(c.g-g)<.02f && Mathf.Abs(c.b-b)<.02f && Mathf.Abs(c.a-a)<.01f;
                Require(Near(mask, .75f, .75f, .75f, .75f) && Near(fallback, .95f, .85f, .80f, 1f),
                    "PICO UI shader lost premultiplied colour or edge coverage");
#else
                Require(Mathf.Abs(mask.a-.75f)<.02f && Mathf.Abs(mask.r-.75f)<.02f && Mathf.Abs(fallback.r-.95f)<.02f &&
                    Mathf.Abs(fallback.a-mask.a)<.01f, "shared UI shader lost edge coverage");
#endif
            }
            finally { RenderTexture.active = saved; RenderTexture.ReleaseTemporary(rt); Destroy(material); Destroy(sample); Destroy(pixel); }
        }

        IEnumerator QuestSearchEntry(CatalogHomeView home)
        {
            TMPro.TMP_InputField field = null;
            yield return Until("search-toolbar", () =>
            {
                field = home.ToolbarRoot.GetComponentInChildren<TMPro.TMP_InputField>();
                return field && field.isActiveAndEnabled && field.IsInteractable();
            });
            var focus = field.gameObject.AddComponent<ReplayProbe>();
#if ABPLAYER_PICO && UNITY_ANDROID && !UNITY_EDITOR
            int submissions = 0;
            void Submitted(string _) => submissions++;
            field.onSubmit.AddListener(Submitted);
#endif
            try
            {
                yield return AimAway(false);
                var rect = (RectTransform)field.transform;
                input.Target = rect.TransformPoint(rect.rect.center);
                yield return Until("quest-search-hover", () => focus.entered > 0 && AimSettled());
                input.Trigger(true);
                yield return Until("quest-search-down", () => focus.downs == 1);
                input.Trigger(false);
                Record("quest-search-field", new { focus.entered, focus.downs, imeSupported = TouchScreenKeyboard.isSupported,
                    inPlaceAllowed = TouchScreenKeyboard.isInPlaceEditingAllowed, model = SystemInfo.deviceModel });
#if UNITY_ANDROID && !UNITY_EDITOR
                yield return Until("quest-keyboard-entry", () => File.Exists(Path.Combine(output, "ime-ready.ack")), 30);
                int editorAction = 0;
                bool committed = false;
                double until = Time.realtimeSinceStartupAsDouble + 8;
                using (var unity = new AndroidJavaClass("com.unity3d.player.UnityPlayer"))
                using (var activity = unity.GetStatic<AndroidJavaObject>("currentActivity"))
                while (editorAction == 0 && Time.realtimeSinceStartupAsDouble < until)
                {
                    var confirmation = new System.Threading.Tasks.TaskCompletionSource<int>();
                    activity.Call("runOnUiThread", new AndroidJavaRunnable(() =>
                    {
                        try
                        {
                            using var inspector = new AndroidJavaClass("android.view.inspector.WindowInspector");
                            using var roots = inspector.CallStatic<AndroidJavaObject>("getGlobalWindowViews");
                            using var ime = activity.Call<AndroidJavaObject>("getSystemService", "input_method");
                            for (int i=roots.Call<int>("size")-1; i>=0; i--)
                            {
                                using var view = roots.Call<AndroidJavaObject>("get", i);
                                using var edit = view.Call<AndroidJavaObject>("findFocus");
                                if (edit == null || !edit.Call<bool>("onCheckIsTextEditor") || !ime.Call<bool>("isActive", edit)) continue;
                                using var info = new AndroidJavaObject("android.view.inputmethod.EditorInfo");
                                using var connection = edit.Call<AndroidJavaObject>("onCreateInputConnection", info);
                                if (connection == null) continue;
                                using var text = new AndroidJavaObject("java.lang.String", "calibration");
                                if (!committed)
                                {
                                    if (!connection.Call<bool>("setComposingText", text, 1) ||
                                        !connection.Call<bool>("commitText", text, 1)) continue;
                                    committed = true;
                                }
                                int action = info.Get<int>("imeOptions") & 255;
                                if (action == 0 || action == 1) action = 6;
                                if (connection.Call<bool>("performEditorAction", action)) { confirmation.SetResult(action); return; }
                            }
                            confirmation.SetResult(0);
                        }
                        catch (Exception e) { confirmation.SetException(e); }
                    }));
                    yield return Until("quest-ime-action", () => confirmation.Task.IsCompleted);
                    editorAction = confirmation.Task.GetAwaiter().GetResult();
                    if (editorAction == 0) yield return new WaitForSecondsRealtime(.15f);
                }
                Record("android-editor-action", new { editorAction });
                Require(editorAction > 0, "Quest IME failed to commit to the active editor");
#else
                yield return Until("quest-keyboard-entry", () => home.State.Search == "calibration", 30);
#endif
                yield return Until("quest-keyboard-done", () => home.State.Search=="calibration" && home.State.Items.Count>0, 25);
                Require(home.State.Search == "calibration", "Quest IME submitted an incomplete query");
                Record("quest-keyboard-submit", new { queryMatched = home.State.Search == "calibration", hits = home.State.Items.Count });
            }
            finally
            {
#if ABPLAYER_PICO && UNITY_ANDROID && !UNITY_EDITOR
                if (field) field.onSubmit.RemoveListener(Submitted);
#endif
#if UNITY_ANDROID && !UNITY_EDITOR
                Record("quest-search-state", new { queryMatched = home.State.Search == "calibration", length=home.State.Search.Length,
                    ups=focus?focus.ups:0, clicks=focus?focus.clicks:0, resultsVisible=home.Grid.isActiveAndEnabled });
#endif
                Destroy(focus);
            }
#if ABPLAYER_PICO && UNITY_ANDROID && !UNITY_EDITOR
            // The keyboard can hand app focus back after the submitted result appears.
            var detector = Interaction.CommonData.GetInputDetector();
            yield return Until("pico-ime-restore", () => OVRManager.hasInputFocus && detector &&
                !detector.IsSuspended && detector.rightSelector.Active && !detector.rightSelector.Pressed &&
                (!field || !field.isFocused) && !TouchScreenKeyboard.visible, 15);
            Require(submissions == 1, "PICO search expected one IME submit, got " + submissions);
            yield return Click(CatalogButton("清除搜索"), "pico-ime-clear");
            yield return Until("pico-ime-cleared", () => string.IsNullOrEmpty(home.State.Search) &&
                home.State.Loaded && home.Grid.isActiveAndEnabled);
            Record("pico-ime-restored", new { submissions, restored = detector.rightSelector.Active });
#endif
        }

        IEnumerator PlaybackHandles(bool hidden)
        {
            var corners = FindObjectsByType<SizeController>(FindObjectsSortMode.None);
            var center = Find<PositionController>();
            var bottom = center.GetComponent<FillAnimationComponent>().targetImage;
            var centerRay = center.positionControllerInteractable.GetComponent<RayInteractable>();
            var centerBox = centerRay.GetComponentInChildren<BoxCollider>(true);
            Require(corners.Length == 2 && Find<UIController>().ChromeVisible != hidden, "playback handles on wrong route");
            foreach (var corner in corners)
            {
                var ray = corner.sizeControllerInteractable.GetComponent<RayInteractable>();
                var box = ray.GetComponentInChildren<BoxCollider>(true);
                string step = "player-handle-" + (hidden ? "hidden-" : "visible-") + corner.horizontalSide.ToString().ToLowerInvariant();
                float overlap = 0;
                void Track()
                {
                    float other = corners.First(x => x != corner).sizeControllerBarImage.fillAmount;
                    overlap = Mathf.Max(overlap, Mathf.Min(bottom.fillAmount, corner.sizeControllerBarImage.fillAmount), other);
                }
                // Keep the ray at the inside edge. Following the animated transform would hide a lost hit.
                Vector3 point = box.center - Vector3.right * corner.SignedOffset(box.size.x * .42f);
                input.Target = box.transform.TransformPoint(point);
                yield return Until(step + "-corner", () =>
                {
                    Track();
                    return input.Ray.Interactable == ray && bottom.fillAmount < .001f &&
                        corner.sizeControllerBarImage.fillAmount > .999f && corner.sizeControllerCanvasGroup.alpha > .99f;
                });
                for (int n = 0; n < 10; n++)
                {
                    yield return null;
                    Require(input.Ray.Interactable == ray, step + ": stationary ray lost the moving graphic");
                }
                input.Target = centerBox.transform.TransformPoint(centerBox.center);
                yield return Until(step + "-bottom", () =>
                {
                    Track();
                    return input.Ray.Interactable == centerRay && bottom.fillAmount > .999f &&
                        corner.sizeControllerBarImage.fillAmount < .001f && center.positionControllerCanvasGroup.alpha > .99f;
                });
                Record(step, new { maxSimultaneousFill = overlap, stationaryRayHeld = true, bottom = bottom.fillAmount,
                    corner = corner.sizeControllerBarImage.fillAmount });
                Require(overlap < .08f, step + ": two handles visible");
                yield return AimAway(false);
            }
        }
    }
}
#endif
