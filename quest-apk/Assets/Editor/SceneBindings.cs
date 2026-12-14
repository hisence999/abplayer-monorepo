using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEngine;
using UnityEngine.Events;

namespace ABPlayer.Editor
{
    internal static class SceneBindings
    {
        internal static void CheckPrivateAddresses(string text, string source)
        {
            var hosts = Regex.Matches(text, @"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2}(?!\d|\.[\w.])");
            foreach (Match match in hosts)
            {
                var octets = match.Value.Split('.');
                if (octets.Length == 4 && octets.All(o => byte.TryParse(o, out _)))
                    throw new InvalidDataException($"Private LAN address in {source}: {match.Value}");
            }
        }

        internal static int CheckEvents(GameObject root, bool repair = false)
        {
            int count = 0;
            foreach (var owner in root.GetComponentsInChildren<MonoBehaviour>(true))
            {
                if (!owner) throw new InvalidDataException("Missing script under " + root.name);
                using var serialized = new SerializedObject(owner);
                var property = serialized.GetIterator();
                bool descend = true;
                while (property.Next(descend))
                {
                    descend = property.propertyType == SerializedPropertyType.Generic ||
                              property.propertyType == SerializedPropertyType.ManagedReference;
                    if (property.name != "m_PersistentCalls") continue;
                    descend = false;
                    var calls = property.FindPropertyRelative("m_Calls");
                    if (calls == null || calls.arraySize == 0) continue;
                    var eventPath = property.propertyPath.Substring(0, property.propertyPath.LastIndexOf('.'));
                    var eventType = EventFieldType(owner.GetType(), eventPath);
                    for (int i = 0; i < calls.arraySize; i++)
                    {
                        var call = calls.GetArrayElementAtIndex(i);
                        var target = call.FindPropertyRelative("m_Target").objectReferenceValue;
                        string method = call.FindPropertyRelative("m_MethodName").stringValue;
                        var mode = (PersistentListenerMode)call.FindPropertyRelative("m_Mode").intValue;
                        Type[] args = mode switch {
                            PersistentListenerMode.EventDefined => eventType.GetMethod("Invoke").GetParameters().Select(p => p.ParameterType).ToArray(),
                            PersistentListenerMode.Void => Type.EmptyTypes,
                            PersistentListenerMode.Int => new[] { typeof(int) },
                            PersistentListenerMode.Float => new[] { typeof(float) },
                            PersistentListenerMode.Bool => new[] { typeof(bool) },
                            PersistentListenerMode.String => new[] { typeof(string) },
                            PersistentListenerMode.Object => new[] { Type.GetType(call.FindPropertyRelative("m_Arguments.m_ObjectArgumentAssemblyTypeName").stringValue, true) },
                            _ => throw new InvalidDataException("Unknown UnityEvent mode: " + mode)
                        };
                        if (!target || UnityEventBase.GetValidMethodInfo(target, method, args)?.ReturnType != typeof(void))
                            throw new InvalidDataException($"Invalid UnityEvent {owner.name}.{eventPath} -> {target}.{method}");
                        var type = target.GetType();
                        string expected = type.FullName + ", " + type.Assembly.GetName().Name;
                        var stored = call.FindPropertyRelative("m_TargetAssemblyTypeName");
                        if (stored.stringValue != expected)
                        {
                            if (!repair) throw new InvalidDataException($"Stale UnityEvent {owner.name}.{eventPath}: {stored.stringValue} -> {expected}");
                            stored.stringValue = expected;
                        }
                        count++;
                    }
                }
                if (repair && serialized.hasModifiedProperties) serialized.ApplyModifiedPropertiesWithoutUndo();
            }
            return count;
        }

        static Type EventFieldType(Type owner, string path)
        {
            foreach (string part in path.Replace(".Array.data[", "[").Split('.'))
            {
                string name = part.Split('[')[0];
                FieldInfo field = null;
                for (Type t = owner; t != null && field == null; t = t.BaseType)
                    field = t.GetField(name, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly);
                if (field == null) throw new InvalidDataException($"Unknown serialized event field {owner}.{name}");
                owner = field.FieldType;
                if (part != name) owner = owner.IsArray ? owner.GetElementType() : owner.GetGenericArguments().Single();
            }
            return owner;
        }
    }
}
