using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ABPlayer.Editor
{
    public static partial class FixedVenueBuilder
    {
        const string TowerPath = "Assets/Environments/Skyline/";
        const string TowerId = "skyline";

        [MenuItem("ABPlayer/Environments/Rebuild Skyline only")]
        public static void BuildSkyline()
        {
            BakeSkyline();
            var catalog = AssetDatabase.LoadAssetAtPath<VirtualEnvironmentCatalog>(Library+"VirtualEnvironmentCatalog.asset");
            AppendVenues(catalog);
            EditorUtility.SetDirty(catalog);
            AssetDatabase.SaveAssets();
            if (Application.isBatchMode) EditorApplication.Exit(0);
        }

        static void TowerTexture(string file, int size, bool linear = false)
        {
            var importer = (TextureImporter)AssetImporter.GetAtPath(TowerPath+file);
            if (!importer) throw new FileNotFoundException(file);
            importer.textureType = TextureImporterType.Default;
            importer.sRGBTexture = !linear;
            bool plate = file is "Carrier.png" or "Clouds.png" or "Patrol.png";
            importer.alphaSource = file=="Floor.png" || plate ? TextureImporterAlphaSource.FromInput : TextureImporterAlphaSource.None;
            importer.alphaIsTransparency = plate;
            importer.mipmapEnabled = true;
            importer.isReadable = false;
            importer.wrapMode = TextureWrapMode.Clamp;
            importer.filterMode = FilterMode.Trilinear;
            importer.anisoLevel = linear || file=="Surfaces.png" ? 4 : 2;
            importer.maxTextureSize = size;
            importer.npotScale = plate || file=="Storm.jpg" ? TextureImporterNPOTScale.ToNearest : TextureImporterNPOTScale.ToLarger;
            var settings = importer.GetPlatformTextureSettings("Android");
            settings.overridden = true;
            settings.maxTextureSize = size;
            settings.format = file is "Manhattan.jpg" or "Storm.jpg" ? TextureImporterFormat.ASTC_8x8 : TextureImporterFormat.ASTC_6x6;
            importer.SetPlatformTextureSettings(settings);
            importer.SaveAndReimport();
        }

        static MeshRenderer SkyPlate(GameObject root,string name,int queue,float distance,
            float bearing,float elevation,float angularWidth,float aspect,Vector3 drift,Color tint)
        {
            string path = TowerPath + name + ".mat";
            var shader = AssetDatabase.LoadAssetAtPath<Shader>(TowerPath+"SkylinePlate.shader");
            var texture = AssetDatabase.LoadAssetAtPath<Texture2D>(TowerPath+name+".png");
            if (!shader || ShaderUtil.ShaderHasError(shader) || !texture) throw new InvalidDataException(name);
            var material = AssetDatabase.LoadAssetAtPath<Material>(path);
            if (!material)
            {
                material = new Material(shader);
                AssetDatabase.CreateAsset(material,path);
            }
            material.shader = shader;
            material.mainTexture = texture;
            material.renderQueue = queue;
            material.SetVector("_Drift",drift);
            // The picker capture runs before any per-frame property block is set.
            material.SetVector("_SkyMotion",new Vector4(0,0,1,1));
            material.SetColor("_Tint",tint);
            EditorUtility.SetDirty(material);

            var layer = new GameObject(name);
            layer.transform.SetParent(root.transform,false);
            var orientation = Quaternion.Euler(-elevation,bearing,0);
            layer.transform.localRotation = orientation;
            layer.transform.localPosition = Vector3.up*FixedVenueAdapter.EyeHeight + orientation*Vector3.forward*distance;
            float width = 2*distance*Mathf.Tan(angularWidth*.5f*Mathf.Deg2Rad);
            layer.transform.localScale = new Vector3(width,width/aspect,1);
            var renderer = AddMesh(layer,Resources.GetBuiltinResource<Mesh>("Quad.fbx"));
            renderer.sharedMaterial = material;
            return renderer;
        }

        static void BakeSkyline()
        {
            TowerTexture("Manhattan.jpg",8192);
            TowerTexture("Storm.jpg",8192);
            TowerTexture("Gallery.png",4096);
            TowerTexture("Forge.png",512);
            TowerTexture("Surfaces.png",2048);
            TowerTexture("Relief.png",2048,true);
            TowerTexture("Floor.png",1024,true);
            TowerTexture("Carrier.png",2048);
            TowerTexture("Clouds.png",1024);
            TowerTexture("Patrol.png",1024);
            const string source = TowerPath+"Skyline.abshow";
            AssetDatabase.ImportAsset(source, ImportAssetOptions.ForceSynchronousImport | ImportAssetOptions.ForceUpdate);
            var mesh = AssetDatabase.LoadAssetAtPath<Mesh>(source);
            var mats = AssetDatabase.LoadAllAssetsAtPath(source).OfType<Material>().OrderBy(m=>m.name).ToArray();
            if (!mesh || mats.Length!=mesh.subMeshCount || mats.Any(m=>!m.shader || ShaderUtil.ShaderHasError(m.shader)))
                throw new InvalidDataException("Invalid Skyline geometry or shader");
            var scene = EditorSceneManager.NewPreviewScene();
            try
            {
                var root = new GameObject("Skyline");
                UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(root,scene);
                var seat = root.AddComponent<FixedVenueAdapter>();
                seat.room = AddMesh(root,mesh);
                seat.room.sharedMaterials = mats;
                seat.skylinePatrol = SkyPlate(root,"Patrol",2550,105,0,0,9.3f,16f/9f,
                    new Vector3(0,0,.4f),new Color(1,1,1,.92f));
                seat.skylinePatrol.transform.localPosition = FixedVenueAdapter.PatrolPosition(0);
                seat.skylinePatrol.enabled = false;
                seat.skylineCarrier = SkyPlate(root,"Carrier",2551,79,22.5f,11.8f,39f,16f/9f,
                    new Vector3(-.057f,.013f,.54f),Color.white);
                seat.skylineClouds = SkyPlate(root,"Clouds",2552,49,23,8,47,16f/9f,
                    new Vector3(-.13f,.012f,.36f),new Color(1,1,1,.48f));
                var screen = new GameObject("FixedScreen");
                screen.transform.SetParent(root.transform,false);
                float scale = FixedVenueAdapter.ScreenScaleFor(TowerId);
                screen.transform.localPosition = FixedVenueAdapter.ScreenCenterFor(TowerId);
                screen.transform.localScale = new Vector3(FixedVenueAdapter.Width*scale,FixedVenueAdapter.Height*scale,1);
                seat.panel = AddMesh(screen,Resources.GetBuiltinResource<Mesh>("Quad.fbx"));
                seat.panel.enabled = false;
                seat.panel.sharedMaterials = Array.Empty<Material>();
                if (!AssetDatabase.IsValidFolder(Library+"Skyline"))
                    AssetDatabase.CreateFolder(Library.TrimEnd('/'),"Skyline");
                const string path = Library+"Skyline/Skyline.prefab";
                PrefabUtility.SaveAsPrefabAsset(root,path,out bool saved);
                if (!saved) throw new IOException(path);
                var cam = new GameObject("Seat").AddComponent<Camera>();
                cam.transform.SetParent(root.transform,false);
                cam.scene = scene;
                cam.transform.localPosition = Vector3.up*FixedVenueAdapter.EyeHeight;
                cam.enabled = false;
                cam.nearClipPlane = .04f;
                cam.farClipPlane = 360f;
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = Color.black;
                const string thumb = Library+"Thumbnails/skyline.png";
                Capture(cam,thumb,528,174,38,-1);
                const string asset = Library+"Descriptors/skyline.asset";
                var d = AssetDatabase.LoadAssetAtPath<VirtualEnvironmentDescriptor>(asset);
                if (!d)
                {
                    d = ScriptableObject.CreateInstance<VirtualEnvironmentDescriptor>();
                    AssetDatabase.CreateAsset(d,asset);
                }
                d.id = TowerId;
                d.displayName = "复仇者大厦";
                d.subtitle = "纽约之巅 · 固定银幕";
                d.sortOrder = 130;
                d.thumbnail = Thumbnail(thumb);
                d.accentColor = new Color(1f,.64f,.34f);
                d.transitionVeilColor = new Color(.016f,.04f,.095f);
                d.resourcesPrefabPath = "Environments/Skyline/Skyline";
                d.usesAmbientFilmTint = d.supportsFilmLink = true;
                d.requiresFilmMirrorTexture = d.hasReverb = false;
                EditorUtility.SetDirty(d);
                PreviewTower(cam,seat);
                var sky = AssetDatabase.LoadAssetAtPath<Texture2D>(TowerPath+"Manhattan.jpg");
            Debug.Log($"[Skyline] {mesh.vertexCount} vertices {mats.Length} batches + up to 3 idle plates, {sky.width}x{sky.height} {sky.format}");
            }
            finally { EditorSceneManager.ClosePreviewScene(scene); }
        }

        static void PreviewTower(Camera cam,FixedVenueAdapter seat)
        {
            string dir = Environment.GetEnvironmentVariable("ABPLAYER_VERIFY_SCRATCH");
            if (string.IsNullOrEmpty(dir)) return;
            Directory.CreateDirectory(dir);
            var props = new MaterialPropertyBlock();
            void Set(float progress, Color tint, float skyTime=0)
            {
                props.SetVector("_HouseLights",FixedVenueAdapter.SkylineLights(progress));
                props.SetVector("_VenueLighting",new Vector4(tint.r,tint.g,tint.b,1));
                seat.ApplySkylineLayers(props,skyTime,progress);
                seat.room.SetPropertyBlock(props);
            }
            void Shot(string id,float pitch=0,float yaw=0,float fov=61) =>
                Capture(cam,Path.Combine(dir,"Unity-"+id+".png"),1664,936,fov,pitch,yaw);
            Set(0,Color.black);
            Shot("Idle");
            Shot("Table",22,-39,54);
            Shot("Pad",6,48,54);
            Shot("Rear",0,180,74);
            Shot("Ceiling",-71,10,84);
            Shot("Left",0,-103,72);
            Shot("Right",0,108,72);
            Set(0,Color.black,5);
            Shot("Event");
            Shot("Carrier",-11.8f,22.5f,31);
            Shot("Storm",-10f,-14f,31);
            string frame = Environment.GetEnvironmentVariable("ABPLAYER_VENUE_FRAME");
            if (!File.Exists(frame)) return;
            var sample = new Texture2D(2,2);
            var material = new Material(Shader.Find("Unlit/Texture"));
            try
            {
                if (!sample.LoadImage(File.ReadAllBytes(frame))) throw new InvalidDataException(frame);
                material.mainTexture = sample;
                seat.panel.sharedMaterial = material;
                seat.panel.enabled = true;
                var film = new Color(.091f,.147f,.206f);
                Set(1,film);
                Shot("Front");
                string checks = Environment.GetEnvironmentVariable("ABPLAYER_TOWER_CHECKS");
                if (!string.IsNullOrEmpty(checks))
                {
                    Directory.CreateDirectory(checks);
                    seat.panel.enabled=false;
                    foreach (float state in new[] { 0f, 1f })
                    foreach (float clock in new[] { 0f, 6f, 12f })
                    {
                        Set(state,Color.black,clock);
                        bool idle = state == 0;
                        if (seat.skylineCarrier.enabled!=idle || seat.skylineClouds.enabled!=idle ||
                            seat.skylinePatrol.enabled!=(idle && clock==6))
                            throw new InvalidOperationException("Unexpected Skyline plate visibility at " + clock);
                        Capture(cam,Path.Combine(checks,$"sky-{state}-{clock}.png"),1664,936,61,0);
                    }
                    seat.panel.enabled=true;
                    foreach (var (name,tint) in new[]{("blue",Color.blue),("red",Color.red),("off",Color.black)})
                    {
                        Color c = Color.black;
                        for (int i=0;i<450;i++) c=FixedVenueAdapter.FilterCampLight(c,tint,1f/90);
                        Set(1,c);
                        Capture(cam,Path.Combine(checks,name+".png"),832,468,61,0);
                    }
                }
                string frames = Environment.GetEnvironmentVariable("ABPLAYER_TOWER_FRAMES");
                if (string.IsNullOrEmpty(frames)) return;
                Directory.CreateDirectory(frames);
                const int fps=30;
                float progress=0, skyTime=0;
                Color current=Color.black;
                for (int i=0;i<fps*27;i++)
                {
                    float t=(float)i/fps-6;
                    bool media = t>=2 && t<6.6f;
                    // A sample frame arriving 850 ms after the simulated play request.
                    // The live player presents its own first frame as soon as available.
                    seat.panel.enabled=media && t>=2.85f;
                    progress=FixedVenueAdapter.AdvanceHouseLights(progress,media,1f/fps);
                    current=FixedVenueAdapter.FilterCampLight(current,seat.panel.enabled?film/.68f:Color.black,1f/fps);
                    if (progress<1) skyTime+=1f/fps;
                    Set(progress,current,skyTime);
                    float Ease(float a,float b) => Mathf.SmoothStep(0,1,Mathf.InverseLerp(a,b,t));
                    float left=Ease(7.1f,9.3f)-Ease(10.4f,14);
                    float rear=Ease(15,19.8f);
                    float right=Ease(10.4f,14)-rear;
                    Capture(cam,Path.Combine(frames,$"{i:D4}.png"),1600,900,61-8*left-7*right+13*rear,
                        21*left+6*right,-39*left+48*right+180*rear);
                }
            }
            finally { Object.DestroyImmediate(material); Object.DestroyImmediate(sample); }
        }
    }
}
