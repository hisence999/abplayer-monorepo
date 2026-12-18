using System.Collections.Generic;
using UnityEngine;
#if !ABPLAYER_PICO
using Meta.XR.MRUtilityKit;
using Labels = Meta.XR.MRUtilityKit.MRUKAnchor.SceneLabels;
#endif

namespace ABPlayer
{
    // Translate the active headset's room data into provider-independent geometry.
    sealed class QuestWindowRoom
    {
        MrukRoomRelight provider;
#if ABPLAYER_PICO
        Transform room;
#else
        MRUKRoom room;
#endif
        int signature;
        bool first = true;
        public bool Pending => provider && provider.WindowRequestPending;
        public void Request()
        {
            provider = Relighted.Instance ? Relighted.Instance.RoomProvider : null;
            if (provider) provider.RequestWindowRoom();
        }

        public bool Changed()
        {
            var next = provider ? provider.WindowRoom : null;
#if ABPLAYER_PICO
            // The provider replaces the tracking root on a new scan. During a scan
            // immutable planes can also arrive in batches under the same root.
            int hash = provider ? provider.WindowPlanes.Count : 0;
#else
            int hash = 17;
            if (next && next.Anchors != null)
                foreach (var a in next.Anchors)
                {
                    if (!a) continue;
                    unchecked
                    {
                        hash = hash*31 + a.GetInstanceID();
                        hash = hash*31 + a.transform.localPosition.GetHashCode();
                        hash = hash*31 + a.transform.localRotation.GetHashCode();
                        hash = hash*31 + a.PlaneRect.GetHashCode();
                        hash = hash*31 + a.VolumeBounds.GetHashCode();
                    }
                }
#endif
            if (!first && room == next && signature == hash) return false;
            room = next;
            signature = hash;
            first = false;
            return true;
        }

        public Transform Fill(OceanWindows windows)
        {
#if ABPLAYER_PICO
            if (!room || !provider) return null;
            foreach (var plane in provider.WindowPlanes)
            {
                Vector2 min = plane.boundary[0], max = min;
                foreach (var point in plane.boundary)
                {
                    min = Vector2.Min(min, point);
                    max = Vector2.Max(max, point);
                }
                var candidate = OceanWindowFit.Inset(new Rect(min, max - min), plane.ceiling);
                if (OceanWindowFit.Fit(candidate, plane.boundary, out var inside))
                    windows.Opening(plane.pose, inside);
            }
            return windows.Openings > 0 ? room : null;
#else
            if (!room || room.Anchors == null) return null;
            var space = room.transform.worldToLocalMatrix;
            foreach (var a in room.Anchors)
            {
                if (!a) continue;
                var local = space * a.transform.localToWorldMatrix;
                if (a.VolumeBounds is Bounds box && !a.HasAnyLabel(Labels.GLOBAL_MESH | Labels.WALL_FACE |
                    Labels.CEILING | Labels.FLOOR | Labels.INVISIBLE_WALL_FACE))
                    windows.Solid(local,box);
                if (!(a.PlaneRect is Rect plane) || !a.HasAnyLabel(Labels.WALL_FACE | Labels.CEILING)) continue;
                bool ceiling = a.HasAnyLabel(Labels.CEILING);
                var candidate = OceanWindowFit.Inset(plane,ceiling);
                if (!ceiling)
                {
                    // Reserve the whole door column even if the handle is at a different height.
                    foreach (var door in room.Anchors)
                    {
                        if (!door || !door.HasAnyLabel(Labels.DOOR_FRAME) || !(door.PlaneRect is Rect opening)) continue;
                        var relative = a.transform.worldToLocalMatrix * door.transform.localToWorldMatrix;
                        Vector3 p = relative.MultiplyPoint3x4(opening.center);
                        if (Mathf.Abs(p.z) > .14f || Mathf.Abs(relative.m22) < .95f) continue;
                        candidate = OceanWindowFit.AvoidDoor(candidate, p.x, opening.width);
                    }
                }
                if (OceanWindowFit.Fit(candidate, a.PlaneBoundary2D, out var inside))
                    windows.Opening(local,inside);
            }
            return windows.Openings > 0 ? room.transform : null;
#endif
        }
    }

    public static class OceanWindowFit
    {
        public static Rect Inset(Rect plane, bool ceiling)
        {
            float top = plane.yMax - .17f;
            float bottom = plane.yMin + (ceiling ? .17f : Mathf.Min(.68f,plane.height * .28f));
            return Rect.MinMaxRect(plane.xMin+.17f, bottom, plane.xMax-.17f, top);
        }
        public static Rect AvoidDoor(Rect r, float center, float width)
        {
            float left = center - width*.5f-.13f, right = center + width*.5f+.13f;
            if (left >= r.xMax || right <= r.xMin) return r;
            if (left - r.xMin > r.xMax - right) r.xMax = left;
            else r.xMin = right;
            return r;
        }

        // For an L-shaped ceiling, require the center inside and reject any rectangle
        // whose interior the polygon crosses, including thin recesses between corners.
        public static bool Fit(Rect r, List<Vector2> polygon, out Rect best)
        {
            best = default;
            if (r.width < .68f || r.height < .55f) return false;
            if (polygon == null || polygon.Count < 3 || Contains(polygon, r)) { best = r; return true; }
            float area = 0;
            for (int nx=6; nx>=2; --nx)
            for (int ny=6; ny>=2; --ny)
            {
                var size = new Vector2(r.width*nx/6f,r.height*ny/6f);
                if (size.x < .68f || size.y < .55f || size.x*size.y <= area) continue;
                for (int x=0;x<=6-nx;x++)
                for (int y=0;y<=6-ny;y++)
                {
                    Rect test = new(r.min + new Vector2(r.width*x/6f,r.height*y/6f), size);
                    if (!Contains(polygon,test)) continue;
                    best = test; area = size.x*size.y;
                }
            }
            return area > 0;
        }

        static bool Contains(List<Vector2> points, Rect r)
        {
            bool inside = false;
            Vector2 c = r.center, a = points[points.Count-1];
            foreach (Vector2 b in points)
            {
                if ((a.y>c.y)!=(b.y>c.y) && c.x < (b.x-a.x)*(c.y-a.y)/(b.y-a.y)+a.x) inside = !inside;
                float lo=0, hi=1;
                if (Intersect(a.x,b.x-a.x,r.xMin-.065f,r.xMax+.065f,ref lo,ref hi) &&
                    Intersect(a.y,b.y-a.y,r.yMin-.065f,r.yMax+.065f,ref lo,ref hi)) return false;
                a=b;
            }
            return inside;
        }
        static bool Intersect(float p,float d,float low,float high,ref float lo,ref float hi)
        {
            if (Mathf.Abs(d)<.00001f) return p>=low && p<=high;
            float a = (low-p)/d, b=(high-p)/d;
            lo=Mathf.Max(lo,Mathf.Min(a,b)); hi=Mathf.Min(hi,Mathf.Max(a,b));
            return lo<=hi;
        }
    }
}
