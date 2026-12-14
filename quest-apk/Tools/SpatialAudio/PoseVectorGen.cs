using System;
using System.Globalization;
using System.IO;
using Unity.Mathematics;
using Random = System.Random;

// Emits rotation test vectors for SpatialDspTest using Unity.Mathematics (Unity's own managed
// math library), so the Java prediction in SpatialDsp.turn is checked against the exact
// rotation convention that SpatialAudioPoseDriver's quaternions produce. UnityEngine's
// Quaternion.AngleAxis is a native call and cannot run outside the editor; Unity.Mathematics
// is its managed equivalent with the same semantics. Build and run through run-tests.ps1.
static class PoseVectorGen
{
    static void Main(string[] args)
    {
        var random = new Random(20260214);
        using var writer = new StreamWriter(args[0]);
        writer.WriteLine("# from(9 floats) spin(3) seconds want(9) -- Unity.Mathematics quaternion.AxisAngle semantics");
        for (int round = 0; round < 80; round++)
        {
            var from = new float[9];
            for (int i = 0; i < 9; i += 3)
            {
                var v = new float3(Next(random), Next(random), Next(random));
                if (math.lengthsq(v) < 1e-4f) v = new float3(0, 0, 1);
                v = math.normalize(v);
                from[i] = v.x; from[i + 1] = v.y; from[i + 2] = v.z;
            }
            var axis = new float3(Next(random), Next(random), Next(random));
            if (math.lengthsq(axis) < 1e-4f) axis = new float3(0, 1, 0);
            axis = math.normalize(axis);
            float rate = (float)(random.NextDouble() * 8.0 - 4.0); // rad/s, well past any real head turn
            float seconds = (float)(random.NextDouble() * 0.25);
            float3 spin = axis * rate;
            quaternion rotation = quaternion.AxisAngle(axis, rate * seconds);
            var want = new float[9];
            for (int i = 0; i < 9; i += 3)
            {
                float3 rotated = math.mul(rotation, new float3(from[i], from[i + 1], from[i + 2]));
                want[i] = rotated.x; want[i + 1] = rotated.y; want[i + 2] = rotated.z;
            }
            writer.WriteLine(Line(from) + " " + Line(new[] { spin.x, spin.y, spin.z }) + " "
                + seconds.ToString("R", CultureInfo.InvariantCulture) + " " + Line(want));
        }
    }

    static string Line(float[] a)
    {
        var p = new string[a.Length];
        for (int i = 0; i < a.Length; i++) p[i] = a[i].ToString("R", CultureInfo.InvariantCulture);
        return string.Join(" ", p);
    }

    static float Next(Random random) => (float)(random.NextDouble() * 2.0 - 1.0);
}
