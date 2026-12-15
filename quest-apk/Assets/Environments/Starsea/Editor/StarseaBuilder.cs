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
        const string Show = "Assets/Environments/Starsea/";
        const string ConcertId = "starsea";

        [MenuItem("ABPlayer/Environments/Rebuild Starsea only")]
        public static void BuildStarsea()
        {
            BakeStarsea();
            var catalog = AssetDatabase.LoadAssetAtPath<VirtualEnvironmentCatalog>(Library+"VirtualEnvironmentCatalog.asset");
            AppendVenues(catalog);
            EditorUtility.SetDirty(catalog);
            AssetDatabase.SaveAssets();
            if (Application.isBatchMode) EditorApplication.Exit(0);
        }

        static void BakeStarsea()
        {
            foreach (string file in new[]{"bowl.jpg","floor.jpg","idle.jpg","steel.jpg","rod.png","bloom.png","beam.png"})
            {
                var importer = (TextureImporter)AssetImporter.GetAtPath(Show+file);
                importer.textureType = TextureImporterType.Default;
                importer.sRGBTexture = true;
                importer.alphaIsTransparency = false;
                importer.wrapMode = TextureWrapMode.Clamp;
                importer.mipmapEnabled = true;
                importer.isReadable = false;
                importer.anisoLevel = file=="floor.jpg" ? 4 : 2;
                importer.npotScale = TextureImporterNPOTScale.ToLarger;
                importer.maxTextureSize = file=="bowl.jpg" ? 4096 : 2048;
                var android = importer.GetPlatformTextureSettings("Android");
                android.overridden = true;
                android.maxTextureSize = importer.maxTextureSize;
                android.format = TextureImporterFormat.ASTC_6x6;
                importer.SetPlatformTextureSettings(android);
                importer.SaveAndReimport();
            }
            const string path = Show+"Starsea.abshow";
            AssetDatabase.ImportAsset(path,ImportAssetOptions.ForceSynchronousImport|ImportAssetOptions.ForceUpdate);
            var mesh=AssetDatabase.LoadAssetAtPath<Mesh>(path);
            var mats=AssetDatabase.LoadAllAssetsAtPath(path).OfType<Material>().OrderBy(m=>m.name).ToArray();
            if (!mesh || mats.Length!=mesh.subMeshCount || mats.Any(m=>!m.shader || ShaderUtil.ShaderHasError(m.shader)))
                throw new InvalidDataException("Invalid Starsea import or shader");
            var scene=EditorSceneManager.NewPreviewScene();
            try
            {
                var root=new GameObject("Starsea");
                UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(root,scene);
                var adapter=root.AddComponent<FixedVenueAdapter>();
                adapter.room=AddMesh(root,mesh);
                adapter.room.sharedMaterials=mats;
                var screen=new GameObject("FixedScreen");
                screen.transform.SetParent(root.transform,false);
                float scale=FixedVenueAdapter.ScreenScaleFor(ConcertId);
                screen.transform.localPosition=FixedVenueAdapter.ScreenCenterFor(ConcertId);
                screen.transform.localScale=new Vector3(FixedVenueAdapter.Width*scale,FixedVenueAdapter.Height*scale,1);
                adapter.panel=AddMesh(screen,Resources.GetBuiltinResource<Mesh>("Quad.fbx"));
                adapter.panel.enabled=false;
                adapter.panel.sharedMaterials=Array.Empty<Material>();
                if (!AssetDatabase.IsValidFolder(Library+"Starsea")) AssetDatabase.CreateFolder(Library.TrimEnd('/'),"Starsea");
                const string prefab=Library+"Starsea/Starsea.prefab";
                PrefabUtility.SaveAsPrefabAsset(root,prefab,out bool saved);
                if (!saved) throw new IOException(prefab);

                var cam=new GameObject("Seated preview").AddComponent<Camera>();
                cam.transform.SetParent(root.transform,false);
                cam.scene=scene;
                cam.transform.localPosition=Vector3.up*FixedVenueAdapter.EyeHeight;
                cam.enabled=false;
                cam.nearClipPlane=.06f;
                cam.farClipPlane=100;
                cam.clearFlags=CameraClearFlags.SolidColor;
                cam.backgroundColor=Color.black;
                const string thumb=Library+"Thumbnails/starsea.png";
                Capture(cam,thumb,528,174,35,-10);
                const string desc=Library+"Descriptors/starsea.asset";
                var d=AssetDatabase.LoadAssetAtPath<VirtualEnvironmentDescriptor>(desc);
                if (!d)
                {
                    d=ScriptableObject.CreateInstance<VirtualEnvironmentDescriptor>();
                    AssetDatabase.CreateAsset(d,desc);
                }
                d.id=ConcertId;
                d.displayName="星海现场";
                d.subtitle="演唱会内场 · 固定银幕";
                d.thumbnail=Thumbnail(thumb);
                d.sortOrder=110;
                d.accentColor=new Color(1,.45f,.69f);
                d.transitionVeilColor=new Color(.092f,.047f,.14f);
                d.resourcesPrefabPath="Environments/Starsea/Starsea";
                d.usesAmbientFilmTint=d.supportsFilmLink=true;
                d.requiresFilmMirrorTexture=false;
                // Concert recordings already carry venue ambience.
                d.hasReverb=false;
                EditorUtility.SetDirty(d);
                CaptureStarsea(cam,adapter);
                Debug.Log($"[Starsea] {mesh.vertexCount} vertices, {mats.Length} batches");
            }
            finally { EditorSceneManager.ClosePreviewScene(scene); }
        }

        static void CaptureStarsea(Camera cam,FixedVenueAdapter adapter)
        {
            string dir=Environment.GetEnvironmentVariable("ABPLAYER_VERIFY_SCRATCH");
            if (string.IsNullOrEmpty(dir)) return;
            Directory.CreateDirectory(dir);
            Capture(cam,Path.Combine(dir,"Unity-Idle.png"),1920,1080,64,-9);
            string sample=Environment.GetEnvironmentVariable("ABPLAYER_VENUE_FRAME");
            if (!File.Exists(sample)) return;
            var frame=new Texture2D(2,2);
            var mat=new Material(Shader.Find("Unlit/Texture"));
            try
            {
                if (!frame.LoadImage(File.ReadAllBytes(sample))) throw new InvalidDataException(sample);
                mat.mainTexture=frame;
                adapter.panel.sharedMaterial=mat;
                adapter.panel.enabled=true;
                var block=new MaterialPropertyBlock();
                block.SetFloat("_BroadcastLive",1);
                block.SetVector("_VenueLighting",new Vector4(.34f,.11f,.19f,.61f));
                adapter.room.SetPropertyBlock(block);
                Capture(cam,Path.Combine(dir,"Unity-Front.png"),1920,1080,64,-9);
                Capture(cam,Path.Combine(dir,"Unity-Side.png"),1920,1080,64,-4,78);
            }
            finally { Object.DestroyImmediate(mat); Object.DestroyImmediate(frame); }
        }
    }
}
