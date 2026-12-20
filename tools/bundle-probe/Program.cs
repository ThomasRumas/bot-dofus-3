using AssetsTools.NET;
using AssetsTools.NET.Extra;

// Counts the asset classes inside a bundle, to see what each client folder really holds.
//   usage: bundle-probe <bundleFile>
public static class Program
{
    public static int Main(string[] args)
    {
        if (args.Length < 1)
        {
            Console.Error.WriteLine("usage: bundle-probe <bundleFile>");
            return 1;
        }
        var manager = new AssetsManager { UseTemplateFieldCache = true, UseRefTypeManagerCache = true };
        var bundle = manager.LoadBundleFile(args[0], true);
        var assetsFile = manager.LoadAssetsFileFromBundle(bundle, 0, false);
        var counts = new Dictionary<AssetClassID, int>();
        foreach (var klass in Enum.GetValues<AssetClassID>())
        {
            int n = assetsFile.file.GetAssetsOfType(klass).Count;
            if (n > 0) counts[klass] = n;
        }
        int total = counts.Values.Sum();
        Console.WriteLine($"{Path.GetFileName(args[0])}: {total} assets");
        foreach (var (klass, n) in counts.OrderByDescending(kv => kv.Value))
            Console.WriteLine($"  {klass}: {n}");
        // list the Texture2D names so we can see the naming scheme (numeric id vs descriptive)
        foreach (var tex in assetsFile.file.GetAssetsOfType(AssetClassID.Texture2D))
        {
            var field = manager.GetBaseField(assetsFile, tex);
            Console.WriteLine($"    Texture2D m_Name={field?["m_Name"]?.AsString} ({field?["m_Width"]?.AsInt}x{field?["m_Height"]?.AsInt})");
        }
        manager.UnloadAll(true);
        return 0;
    }
}