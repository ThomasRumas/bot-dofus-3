using AssetsTools.NET;
using AssetsTools.NET.Extra;

// Dumps the full base-field structure of MonoBehaviour assets in a bundle, including the
// objects behind the references registry (interactive elements, map-element prefabs, …).
//   usage: field-dump <bundleFile> [classNameOrFieldFilter] [--name <monoName>]
// The filter matches either a field name of a top-level MonoBehaviour or the class name of
// a referenced object; empty filter dumps everything (registry expansion is capped).
// --name keeps only MonoBehaviours whose m_Name contains the given value.
public static class Program
{
    private const int RefBudget = 25; // refs dumped per registry when no filter is set

    public static int Main(string[] args)
    {
        if (args.Length < 1)
        {
            Console.Error.WriteLine("usage: field-dump <bundleFile> [classNameOrFieldFilter] [--name <monoName>]");
            return 1;
        }
        var manager = new AssetsManager { UseTemplateFieldCache = true, UseRefTypeManagerCache = true };
        var bundle = manager.LoadBundleFile(args[0], true);
        var assetsFile = manager.LoadAssetsFileFromBundle(bundle, 0, false);
        string filter = "";
        string nameFilter = "";
        for (int i = 1; i < args.Length; i++)
        {
            if (args[i] == "--name" && i + 1 < args.Length) nameFilter = args[++i];
            else if (filter == "") filter = args[i];
        }
        int shown = 0;
        foreach (var mono in assetsFile.file.GetAssetsOfType(AssetClassID.MonoBehaviour))
        {
            var baseField = manager.GetBaseField(assetsFile, mono);
            string name = Str(baseField, "m_Name");
            if (nameFilter != "" && !name.Contains(nameFilter)) continue;
            if (filter != "" && !HasField(baseField, filter) && !RegistryHas(baseField, filter)) continue;
            Console.WriteLine($"== MonoBehaviour m_Name={name} ==");
            Dump(baseField, 0, filter);
            if (++shown >= 6) break;
        }
        manager.UnloadAll(true);
        return 0;
    }

    private static bool HasField(AssetTypeValueField? field, string needle)
    {
        if (field == null) return false;
        if (field.FieldName.Contains(needle)) return true;
        foreach (var child in field.Children)
            if (HasField(child, needle)) return true;
        return false;
    }

    private static ManagedReferencesRegistry? RegistryOf(AssetTypeValueField field)
    {
        var refs = field?["references"];
        return refs?.Value?.ValueType == AssetValueType.ManagedReferencesRegistry
            ? refs.Value.AsManagedReferencesRegistry
            : null;
    }

    private static bool RegistryHas(AssetTypeValueField field, string needle)
    {
        var registry = RegistryOf(field);
        if (registry == null) return false;
        foreach (var r in registry.references)
            if (r.type != null && r.type.ClassName.Contains(needle, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    private static string Str(AssetTypeValueField? field, string name)
    {
        var child = field?[name];
        return child != null && child.Value != null && child.Value.ValueType == AssetValueType.String
            ? child.AsString
            : "";
    }

    private static void Dump(AssetTypeValueField field, int depth, string filter)
    {
        if (field == null || depth > 12) return;
        string pad = new string(' ', depth * 2);
        string value = "";
        if (field.Value != null && field.Value.ValueType != AssetValueType.ManagedReferencesRegistry)
            value = field.Value.ValueType switch
            {
                AssetValueType.String => field.AsString,
                AssetValueType.Int32 or AssetValueType.Int64 => field.AsLong.ToString(),
                AssetValueType.UInt32 or AssetValueType.UInt64 => field.AsULong.ToString(),
                AssetValueType.Float or AssetValueType.Double => field.AsDouble.ToString(),
                _ => field.Value.ValueType.ToString(),
            };
        Console.WriteLine($"{pad}{field.FieldName} [{field.Value?.ValueType}] {value}");

        if (field.Value?.ValueType == AssetValueType.ManagedReferencesRegistry)
        {
            var registry = field.Value.AsManagedReferencesRegistry;
            int budget = filter == "" ? RefBudget : int.MaxValue;
            int dumped = 0;
            foreach (var r in registry.references)
            {
                if (r.data == null || r.type == null) continue;
                if (filter != "" && !r.type.ClassName.Contains(filter, StringComparison.OrdinalIgnoreCase)) continue;
                if (dumped >= budget) { Console.WriteLine($"{pad}… {registry.references.Count - dumped} more refs not shown"); break; }
                Console.WriteLine($"{pad}REF [{r.type.ClassName}] rid={r.rid}");
                Dump(r.data, depth + 1, filter);
                dumped++;
            }
            return;
        }
        foreach (var child in field.Children)
            Dump(child, depth + 1, filter);
    }
}