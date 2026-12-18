#if ABPLAYER_PICO && UNITY_EDITOR
using System;
using System.IO;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace ABPlayer
{
    internal sealed partial class EnvironmentFilmLight
    {
        // Render from the actual prefab in a preview scene. The meadow is a self-contained
        // stand-in for the decoder. It passes through the same radiance filter as a film.
        public static void RenderScreeningRoom()
        {
            var dest=Environment.GetEnvironmentVariable("ABPLAYER_STUDIO_PREVIEW");
            if (string.IsNullOrEmpty(dest)) throw new InvalidOperationException("Set ABPLAYER_STUDIO_PREVIEW");
            Directory.CreateDirectory(dest);
            var scene=EditorSceneManager.NewPreviewScene();
            var catalog=VirtualEnvironmentCatalog.LoadOrCreateFallback();
            var desc=catalog.FindById(ScreeningRoom.Id);
            CheckThat(desc && desc.TryGetReverbProfile(out var profile) && profile.Decay<.25f &&
                FixedVenueAdapter.IsFixedVenueId(desc.id),"Screening room descriptor");
            var film=new EnvironmentFilmLight();
            var movie=new RenderTexture(1920,1080,24,RenderTextureFormat.ARGB32);
            var material=new Material(Shader.Find("Unlit/Texture")) {mainTexture=movie};
            var old=RenderTexture.active;
            try
            {
                var camera=new GameObject("Audience").AddComponent<Camera>();
                SceneManager.MoveGameObjectToScene(camera.gameObject,scene);
                camera.scene=scene;
                camera.enabled=false;
                camera.clearFlags=CameraClearFlags.SolidColor;
                camera.backgroundColor=Color.magenta;
                camera.nearClipPlane=.025f;
                camera.farClipPlane=1500;
                camera.transform.position=Vector3.up*1.55f;
                camera.fieldOfView=57;
                camera.aspect=16f/9;
                var meadow=Object.Instantiate(Resources.Load<GameObject>("Environments/MistMeadow/MistMeadow"));
                SceneManager.MoveGameObjectToScene(meadow,scene);
                camera.targetTexture=movie;
                camera.Render();
                camera.targetTexture=null;
                Object.DestroyImmediate(meadow);

                var prefab=Resources.Load<GameObject>(desc.resourcesPrefabPath);
                CheckThat(prefab,"Screening room import failed");
                var root=Object.Instantiate(prefab);
                SceneManager.MoveGameObjectToScene(root,scene);
                var adapter=root.GetComponent<FixedVenueAdapter>();
                CheckThat(adapter && adapter.room && adapter.room.sharedMaterial.shader.isSupported &&
                    adapter.panel && adapter.panel.transform.position==ScreeningRoom.Centre,"Screening room prefab");
                var screen=adapter.panel.transform;
                adapter.panel.sharedMaterial=material;
                var props=new MaterialPropertyBlock();
                void House(float level)
                {
                    props.SetFloat("_House",level);
                    props.SetVector("_VenueLighting",new Vector4(0,0,0,1));
                    adapter.room.SetPropertyBlock(props);
                }

                var eye=new Vector3(0,FixedVenueAdapter.EyeHeight,0);
                camera.transform.position=eye;
                ScreeningRoom.Directions(root.transform,camera.transform,out var c,out var l,out var r);
                CheckThat(l.x<-.55f && r.x>.55f && Mathf.Abs(r.x+l.x)<.001f &&
                    c.y<-.24f && c.z>.89f,"Speaker locations");
                camera.transform.rotation=Quaternion.Euler(0,90,0);
                ScreeningRoom.Directions(root.transform,camera.transform,out var turned,out _,out _);
                CheckThat(Vector3.Distance(camera.transform.rotation*turned,c)<.001f,"Speaker follows head");
                var t=1f;
                for(int k=0;k<240;k++) t=ScreeningRoom.Fade(t,true,true,1f/90);
                CheckThat(t<.055f && ScreeningRoom.Fade(t,true,false,.06f)>t,"House fade");
                Color32[] Take(string filename,Vector3 position,float pitch=0,float yaw=0,
                    float fov=66,int width=1440,int height=900)
                {
                    camera.transform.SetPositionAndRotation(position,Quaternion.Euler(pitch,yaw,0));
                    camera.aspect=(float)width/height;
                    camera.fieldOfView=fov;
                    var rt=RenderTexture.GetTemporary(width,height,24,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Default,4);
                    var tex=new Texture2D(width,height,TextureFormat.RGB24,false);
                    try
                    {
                        camera.targetTexture=rt;
                        camera.Render();
                        RenderTexture.active=rt;
                        tex.ReadPixels(new Rect(0,0,width,height),0,0);
                        tex.Apply();
                        if (filename!=null) File.WriteAllBytes(Path.Combine(dest,filename+".png"),tex.EncodeToPNG());
                        var pixels=tex.GetPixels32();
                        int uncovered=0;
                        foreach(var pixel in pixels) if(pixel.r>241 && pixel.g<22 && pixel.b>241) uncovered++;
                        CheckThat(uncovered<pixels.Length/1000,"Uncovered surfaces "+filename);
                        return pixels;
                    }
                    finally
                    {
                        camera.targetTexture=null;
                        RenderTexture.active=old;
                        RenderTexture.ReleaseTemporary(rt);
                        Object.DestroyImmediate(tex);
                    }
                }

                House(1);
                var bright=Take("House",eye);
                Take("Seats",new Vector3(.75f,1.44f,2.88f),14f,195f,71);
                Take("Wide",new Vector3(-.14f,1.31f,-.112f),.25f,2f,78,1600,948);
                Take("Detail",new Vector3(.48f,1.14f,1.39f),-5,48,59,1152,864);
                Take("Weave",new Vector3(-.12f,1.14f,-.13f),25,8,54,1152,864);
                adapter.panel.enabled=true;
                House(t);
                var dark=Take(null,eye);
                CheckThat(film.Prepare(),"Film light unavailable");
                film.Filter(movie,true,0,false,new Vector4(1,1,1,1),Vector4.zero,Vector2.one,false,true);
                film.Bind(screen.position,screen.right*screen.localScale.x*.5f,
                    screen.up*screen.localScale.y*.5f,.85f,0);
                var linked=Take("Film",eye);
                Take("Side",new Vector3(-1.18f,1.22f,.046f),0,22,63);
                Take("Show",new Vector3(-.14f,1.31f,-.112f),.25f,2f,78,1600,948);
                // Also exercise a second source with a more saturated palette.
                root.SetActive(false);
                film.Stop();
                Shader.SetGlobalVector("_ABPFilmOrigin",Vector4.zero);
                camera.transform.SetPositionAndRotation(eye,Quaternion.identity);
                camera.aspect=16f/9;
                camera.fieldOfView=70;
                var lake=Object.Instantiate(Resources.Load<GameObject>("Environments/ObsidianLake/ObsidianLake"));
                SceneManager.MoveGameObjectToScene(lake,scene);
                camera.targetTexture=movie;
                camera.Render();
                camera.targetTexture=null;
                Object.DestroyImmediate(lake);
                root.SetActive(true);
                film.Filter(movie,true,0,false,Vector4.one,Vector4.zero,Vector2.one,false,true);
                film.Bind(screen.position,screen.right*screen.localScale.x*.5f,
                    screen.up*screen.localScale.y*.5f,.85f,0);
                Take("Lake",new Vector3(0,1.30f,-.07f),0,0,77,1600,948);
                House(.55f);
                Take("screening-room",eye,-3,0,43,528,174);

                int unlit=0,lit=0,house=0,count=0,delta=0;
                for(int y=0;y<900;y++)
                for(int x=0;x<1440;x++)
                {
                    int i=y*1440+x;
                    if(x>405 && x<1035 && y>360 && y<625)
                        delta=Math.Max(delta,Math.Abs(linked[i].r-dark[i].r)+Math.Abs(linked[i].g-dark[i].g)+Math.Abs(linked[i].b-dark[i].b));
                    if(x>306 && x<1134 && y>256 && y<744) continue;
                    house+=bright[i].g; unlit+=dark[i].g; lit+=linked[i].g; count++;
                }
                Debug.Log($"[ScreeningRoom] House {house/(float)count:F2}, dim {unlit/(float)count:F2}, linked {lit/(float)count:F2}, video max delta {delta}");
                CheckThat(unlit<house*.58f && lit>unlit+count*2 && delta<=2,"Room response");
            }
            finally
            {
                film.Dispose();
                RenderTexture.active=old;
                if (catalog && (catalog.hideFlags & HideFlags.DontSave) == HideFlags.DontSave) Object.DestroyImmediate(catalog);
                Object.DestroyImmediate(material);
                Object.DestroyImmediate(movie);
                EditorSceneManager.ClosePreviewScene(scene);
            }
        }
    }
}
#endif
