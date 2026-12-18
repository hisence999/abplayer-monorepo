#if ABPLAYER_PICO || UNITY_EDITOR
using UnityEngine;

namespace ABPlayer
{
    // All measurements are in metres relative to the listening seat. The mesh
    // importer and the pose driver must agree even with a pillarboxed film.
    public static class ScreeningRoom
    {
        public const string Id = "screening-room";
        public const float Scale = .76f;
        public static readonly Vector3 Centre = new(0,1.48f,2.99f);
        public static readonly Vector3 CentreDriver = new(0,.374f,2.716f);
        public static readonly Vector3 RightDriver = new(1.931f,1.014f,2.598f);
        public static readonly Vector3 LeftDriver = Vector3.Scale(RightDriver,new Vector3(-1,1,1));

        public static void Directions(Transform room, Transform head,
            out Vector3 centre, out Vector3 left, out Vector3 right)
        {
            Quaternion inverse = Quaternion.Inverse(head.rotation);
            var eye = head.position;
            Vector3 Local(Vector3 p) => inverse * (room.TransformPoint(p)-eye).normalized;
            centre = Local(CentreDriver);
            left = Local(LeftDriver);
            right = Local(RightDriver);
        }

        // In linear light. Brief pauses and decoder stalls should not flare
        // the house lamps between shots. Allow time for dark adaptation.
        public static float Fade(float value, bool media, bool rolling, float elapsed)
        {
            float to = !media ? 1f : rolling ? .048f : .32f;
            return Mathf.Lerp(value,to,1f-Mathf.Exp(-Mathf.Clamp(elapsed,0,.08f)*(value > to ? 2.3f : 1.6f)));
        }
    }
}
#endif
