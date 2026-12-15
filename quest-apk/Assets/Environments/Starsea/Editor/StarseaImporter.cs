using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using UnityEditor;
using UnityEditor.AssetImporters;
using UnityEngine;
using UnityEngine.Rendering;

namespace ABPlayer.Editor
{
    // Source is written by Tools/Starsea/export.py. No GLB decoder or crowd hierarchy at runtime.
    [ScriptedImporter(1, "abshow")]
    public sealed class StarseaImporter : ScriptedImporter
    {
        public override void OnImportAsset(AssetImportContext ctx)
        {
            using var file = File.OpenRead(ctx.assetPath);
            using var gzip = new GZipStream(file, CompressionMode.Decompress);
            using var input = new BinaryReader(gzip);
            if (input.ReadUInt32() != 0x31414553) throw new InvalidDataException(ctx.assetPath);
            int groups = input.ReadInt32();
            if (groups <= 0 || groups > 32) throw new InvalidDataException("Invalid batch count");
            var pos = new List<Vector3>();
            var colors = new List<Color32>();
            var uv = new List<Vector2>();
            var cues = new List<Vector4>();
            var indices = new int[groups][];
            string folder = Path.GetDirectoryName(ctx.assetPath).Replace('\\','/') + "/";
            ctx.DependsOnArtifact(folder+"Starsea.shader");
            var shader = AssetDatabase.LoadAssetAtPath<Shader>(folder+"Starsea.shader");
            if (!shader) throw new InvalidDataException("Missing Starsea shader");
            for (int s=0; s<groups; s++)
            {
                bool additive = input.ReadBoolean();
                int style = input.ReadByte();
                string map = input.ReadString();
                var mat = new Material(shader) { name = "Batch"+s.ToString("D2"), renderQueue = additive ? 2650 : 2000 };
                mat.SetFloat("_Add",additive ? 1 : 0);
                mat.SetFloat("_Write",additive ? 0 : 1);
                mat.SetFloat("_Style",style);
                if (map.Length > 0)
                {
                    if (map != Path.GetFileName(map)) throw new InvalidDataException(map);
                    ctx.DependsOnArtifact(folder+map);
                    mat.mainTexture = AssetDatabase.LoadAssetAtPath<Texture2D>(folder+map);
                    if (!mat.mainTexture) throw new InvalidDataException(map);
                }
                ctx.AddObjectToAsset(mat.name,mat);
                int n=input.ReadInt32(), count=input.ReadInt32(), start=pos.Count;
                if (n<=0 || n>300000-start || count<=0 || count>900000 || count%3!=0)
                    throw new InvalidDataException("Invalid geometry counts");
                for (int j=0;j<n;j++)
                {
                    pos.Add(new Vector3(input.ReadSingle(),input.ReadSingle(),input.ReadSingle()));
                    colors.Add(new Color32(input.ReadByte(),input.ReadByte(),input.ReadByte(),input.ReadByte()));
                    uv.Add(new Vector2(input.ReadSingle(),input.ReadSingle()));
                    cues.Add(new Vector4(input.ReadSingle(),input.ReadSingle(),input.ReadSingle(),input.ReadSingle()));
                }
                indices[s]=new int[count];
                for (int j=0;j<count;j++)
                {
                    int i=input.ReadInt32();
                    if ((uint)i>=(uint)n) throw new InvalidDataException("Bad vertex index");
                    indices[s][j]=start+i;
                }
            }
            var mesh=new Mesh { name="Starsea", indexFormat=IndexFormat.UInt32 };
            mesh.SetVertices(pos);
            mesh.SetColors(colors);
            mesh.SetUVs(0,uv);
            mesh.SetUVs(1,cues);
            mesh.subMeshCount=groups;
            for (int s=0;s<groups;s++) mesh.SetTriangles(indices[s],s,false);
            mesh.RecalculateBounds();
            var bounds=mesh.bounds;
            bounds.Expand(new Vector3(.5f,5,.5f));
            mesh.bounds=bounds;
            mesh.UploadMeshData(true);
            ctx.AddObjectToAsset("Arena",mesh);
            ctx.SetMainObject(mesh);
        }
    }
}
