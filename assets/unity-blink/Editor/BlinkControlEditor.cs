using UnityEditor;
using UnityEngine;

[CustomEditor(typeof(BlinkControl))]
public sealed class BlinkControlEditor : Editor
{
    // The scene verification calls the same edit as the Inspector slider.
    internal void SetValue(float blink)
    {
        var ctrl = (BlinkControl)target;
        blink = Mathf.Clamp(blink, 0f, 100f);
        if (ctrl.Blink == blink) return;
        var shapes = ctrl.GetComponentsInChildren<SkinnedMeshRenderer>(true);
        Undo.RecordObject(ctrl, "Set facial blink");
        Undo.RecordObjects(shapes, "Update expression meshes");
        ctrl.Blink = blink;
        ctrl.Apply();
        if (PrefabUtility.IsPartOfPrefabInstance(ctrl)) PrefabUtility.RecordPrefabInstancePropertyModifications(ctrl);
        foreach (var s in shapes)
            if (PrefabUtility.IsPartOfPrefabInstance(s)) PrefabUtility.RecordPrefabInstancePropertyModifications(s);
        EditorUtility.SetDirty(ctrl);
        SceneView.RepaintAll();
        EditorApplication.QueuePlayerLoopUpdate();
    }
    public override void OnInspectorGUI()
    {
        var ctrl = (BlinkControl)target;
        EditorGUILayout.LabelField("眼睑开合", EditorStyles.boldLabel);
        var blink = EditorGUILayout.Slider("Blink", ctrl.Blink, 0f, 100f);
        using (new EditorGUILayout.HorizontalScope())
        {
            if (GUILayout.Button("睁眼")) blink = 0f;
            if (GUILayout.Button("半闭")) blink = 50f;
            if (GUILayout.Button("闭眼")) blink = 100f;
        }
        SetValue(blink);
        float t=ctrl.Blink*.01f;
        EditorGUILayout.HelpBox($"当前弧度补偿 {400*t*(1-t):0.0}% · 调整时可在场景或游戏视图观察。", MessageType.None);
        var sceneView = SceneView.lastActiveSceneView;
        var portrait = Camera.main;
        if (sceneView && portrait && portrait.orthographic && portrait.gameObject.scene == ctrl.gameObject.scene &&
            GUILayout.Button("在场景视图对准脸部"))
        {
            var tr = portrait.transform;
            sceneView.orthographic = true;
            var aspect = sceneView.camera.aspect;
            sceneView.LookAtDirect(tr.position + tr.forward * .65f, tr.rotation,
                                   portrait.orthographicSize * Mathf.Sqrt(1f + aspect * aspect));
            sceneView.Repaint();
        }
    }
}
