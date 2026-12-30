using UnityEngine;
using System;

/// <summary>Mirrors normalized Blink and optional corrective Arc across all child facial meshes.</summary>
[ExecuteAlways, DisallowMultipleComponent]
[AddComponentMenu("Expression Study/Blink")]
public sealed class BlinkControl : MonoBehaviour
{
    [Range(0f, 100f), Tooltip("睁眼 0  ·  半闭 50  ·  闭眼 100")]
    public float Blink;
    [NonSerialized] bool refresh = true;
    [NonSerialized] float last;
    void OnEnable() { refresh = true; }
    void OnValidate() { refresh = true; }
    void OnTransformChildrenChanged() { refresh = true; }
    void Update() { if (refresh || last != Blink) Apply(); }

    public static bool Matches(string name, string key)
    {
        return name == key || name.EndsWith("." + key, StringComparison.Ordinal)
             || name.EndsWith("|" + key, StringComparison.Ordinal)
             || name.EndsWith("::" + key, StringComparison.Ordinal);
    }
    public void Apply()
    {
        Blink = Mathf.Clamp(Blink, 0, 100);
        float t = Blink * 0.01f;
        foreach (var renderer in GetComponentsInChildren<SkinnedMeshRenderer>(true))
        {
            var mesh = renderer.sharedMesh;
            if (!mesh) continue;
            for (int i=0; i<mesh.blendShapeCount; i++)
            {
                string name = mesh.GetBlendShapeName(i);
                bool main = Matches(name, "Blink");
                if (!main && !Matches(name, "Arc")) continue;
                int count = mesh.GetBlendShapeFrameCount(i);
                if (count < 1) continue;
                float max = mesh.GetBlendShapeFrameWeight(i, count - 1);
                renderer.SetBlendShapeWeight(i, max * (main ? t : 4f * t * (1f - t)));
            }
        }
        last = Blink;
        refresh = false;
    }
}
