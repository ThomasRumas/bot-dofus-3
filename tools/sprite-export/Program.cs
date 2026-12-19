using AssetsTools.NET;
using AssetsTools.NET.Extra;
using AssetsTools.NET.Texture;
using System.IO.Compression;
using System.Text.RegularExpressions;

// Exports the sprites of a local Dofus 3 client as PNG files so the harvest graphics
// (gfx_id) can be matched to the resource items by eye.
//   usage: sprite-export <contentDir> <outDir> [idFilterFile]
//   idFilterFile: one id per line; when given, only those textures are written.
// The texture bundles used are mapgfx_1x_* (map decor and harvest graphics) and
// item_assets_1x (the item icons); each texture is written as "<texture name>.png".
public static class Program
{
    public static int Main(string[] args)
    {
        if (args.Length < 2)
        {
            Console.Error.WriteLine("usage: sprite-export <contentDir> <outDir> [idFilterFile]");
            return 1;
        }
        var contentDir = args[0];
        var outDir = args[1];
        var wanted = new HashSet<long>();
        if (args.Length > 2)
            foreach (var line in File.ReadLines(args[2]))
                if (long.TryParse(line.Trim(), out var id)) wanted.Add(id);
        Directory.CreateDirectory(outDir);

        // the bundle kind decides the sub-folder, so an id that exists in both sets (a map
        // graphic and an item icon with the same number) never overwrites the other one.
        var bundles = new (string Pattern, string SubDir)[] { ("mapgfx_1x_*.bundle", "gfx"), ("item_assets_1x.bundle", "items") }
            .SelectMany(k => Directory.GetFiles(contentDir, k.Pattern, SearchOption.AllDirectories)
                .Select(p => (Path: p, k.SubDir)))
            .DistinctBy(b => b.Path, StringComparer.Ordinal)
            .OrderBy(b => b.Path, StringComparer.Ordinal)
            .ToList();
        Console.WriteLine($"{bundles.Count} texture bundles");

        var manager = new AssetsManager { UseTemplateFieldCache = true, UseRefTypeManagerCache = true, UseMonoTemplateFieldCache = true };
        int written = 0, failed = 0, badData = 0;
        foreach (var (bundlePath, subDir) in bundles)
        {
            Directory.CreateDirectory(Path.Combine(outDir, subDir));
            var bundle = manager.LoadBundleFile(bundlePath, true);
            var assetsFile = manager.LoadAssetsFileFromBundle(bundle, 0, false);
            foreach (var asset in assetsFile.file.GetAssetsOfType(AssetClassID.Texture2D))
            {
                var baseField = manager.GetBaseField(assetsFile, asset);
                if (!long.TryParse(baseField?["m_Name"]?.AsString ?? "", out var id)) continue;
                if (wanted.Count > 0 && !wanted.Contains(id)) continue;
                // the map graphics live in the bundle of their id range (mapgfx_1x_600 holds 600..699),
                // and those bundles also carry unrelated sprites with the same numbers: only the
                // range bundle counts, or the picture would be the wrong one.
                if (subDir == "gfx")
                {
                    var range = long.Parse(Regex.Match(Path.GetFileName(bundlePath), @"^mapgfx_1x_(\d+)_").Groups[1].Value);
                    if (id - id % 100 != range) continue;
                }
                var path = Path.Combine(outDir, subDir, $"{id}.png");
                try
                {
                    var tex = TextureFile.ReadTextureFile(baseField);
                    var raw = tex.FillPictureData(assetsFile);
                    if (raw == null || raw.Length == 0) { badData++; continue; }
                    var pixels = TextureFile.DecodeManagedData(raw, (TextureFormat)tex.m_TextureFormat, tex.m_Width, tex.m_Height, false, null);
                    if (pixels == null || pixels.Length < tex.m_Width * tex.m_Height * 4) { badData++; continue; }
                    File.WriteAllBytes(path, Png.Encode(pixels, tex.m_Width, tex.m_Height));
                    written++;
                }
                catch (Exception e)
                {
                    failed++;
                    if (failed < 4) Console.Error.WriteLine($"{id}: {e.GetType().Name}: {e.Message}");
                }
            }
            manager.UnloadBundleFile(bundle);
        }
        Console.WriteLine($"png: {written}, no/short pixel data: {badData}, decode failures: {failed}");
        manager.UnloadAll(true);
        return 0;
    }
}

// Minimal PNG writer: the pixel buffers come out of the texture decoders as RGBA, and
// nothing in the .NET BCL encodes that, so the chunks are written by hand.
internal static class Png
{
    public static byte[] Encode(byte[] rgba, int width, int height)
    {
        // one filter byte (0 = none) per scanline
        var stride = width * 4 + 1;
        var raw = new byte[height * stride];
        for (int y = 0; y < height; y++)
            Buffer.BlockCopy(rgba, y * width * 4, raw, y * stride + 1, width * 4);

        // IDAT is a zlib stream: 2 header bytes, the deflate data, then the Adler-32 of raw.
        using var zlib = new MemoryStream();
        zlib.Write([0x78, 0x01]);
        using (var deflate = new DeflateStream(zlib, CompressionLevel.Optimal, leaveOpen: true))
            deflate.Write(raw);
        zlib.Write(Be32(Adler(raw)));

        using var ms = new MemoryStream();
        ms.Write([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]);
        Chunk(ms, "IHDR", Ihdr(width, height));
        Chunk(ms, "IDAT", zlib.ToArray());
        Chunk(ms, "IEND", []);
        return ms.ToArray();
    }

    // width, height, bit depth 8, colour type 6 (RGBA), no compression/filter/interlace
    private static byte[] Ihdr(int width, int height)
    {
        var b = new byte[13];
        Buffer.BlockCopy(Be32((uint)width), 0, b, 0, 4);
        Buffer.BlockCopy(Be32((uint)height), 0, b, 4, 4);
        b[8] = 8; b[9] = 6; // bit depth 8, colour type RGBA
        return b;
    }

    private static uint Adler(byte[] data)
    {
        uint a = 1, b = 0;
        foreach (var x in data) { a = (a + x) % 65521; b = (b + a) % 65521; }
        return (b << 16) | a;
    }

    private static byte[] Be32(uint value) => [(byte)(value >> 24), (byte)(value >> 16), (byte)(value >> 8), (byte)value];

    private static void Chunk(MemoryStream ms, string name, byte[] data)
    {
        var label = System.Text.Encoding.ASCII.GetBytes(name);
        ms.Write(Be32((uint)data.Length));
        ms.Write(label);
        ms.Write(data);
        ms.Write(Be32(Crc32(label.Concat(data).ToArray())));
    }

    private static uint Crc32(byte[] data)
    {
        uint crc = 0xFFFFFFFF;
        foreach (var b in data)
        {
            crc ^= b;
            for (int i = 0; i < 8; i++) crc = (crc >> 1) ^ (0xEDB88320 & (uint)(-(crc & 1)));
        }
        return crc ^ 0xFFFFFFFF;
    }
}
