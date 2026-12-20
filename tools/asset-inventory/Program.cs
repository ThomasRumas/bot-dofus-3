using AssetsTools.NET;
using AssetsTools.NET.Extra;
using AssetsTools.NET.Texture;
using Microsoft.Data.Sqlite;
using System.IO.Compression;
using System.Text.RegularExpressions;

// Builds the studio's asset inventory: metadata-only sqlite + cached thumbnails.
//   usage: asset-inventory <contentDir> <outDir> <idsFile> [--dirs d1,d2,...]
//   idsFile: one numeric id per line (map gfx ids + harvestable icon ids); textures
//   named with those ids get metadata + thumbnails, whatever bundle they live in.
// Asset classes recorded: Texture2D, Sprite, SpriteAtlas, Mesh, GameObject (prefab),
// Material. Meshes/prefabs/materials/atlases are recorded as metadata only (no 3D
// extraction); textures named by an id are decoded into <=256px thumbnails.
public static class Program
{
    private const int ThumbMax = 256;

    private static readonly AssetClassID[] Classes =
        [AssetClassID.Texture2D, AssetClassID.Sprite, AssetClassID.Mesh, AssetClassID.GameObject, AssetClassID.Material];

    public static int Main(string[] args)
    {
        if (args.Length < 3)
        {
            Console.Error.WriteLine("usage: asset-inventory <contentDir> <outDir> <idsFile> [--dirs d1,d2,...]");
            return 1;
        }
        var contentDir = args[0];
        var outDir = args[1];
        var wanted = new HashSet<long>();
        foreach (var line in File.ReadLines(args[2]))
            if (long.TryParse(line.Trim(), out var id)) wanted.Add(id);

        var dirs = new[] { "Map/Textures", "Map/Data", "Picto", "Characters/Bones", "Characters/Vfx", "Data" };
        for (int i = 3; i < args.Length - 1; i++)
            if (args[i] == "--dirs") dirs = args[i + 1].Split(',', StringSplitOptions.RemoveEmptyEntries);

        Directory.CreateDirectory(outDir);
        Directory.CreateDirectory(Path.Combine(outDir, "thumbs"));

        // SpriteAtlas is not in every AssetsTools.NET build: resolve it defensively.
        var classes = new List<AssetClassID>(Classes);
        if (Enum.TryParse<AssetClassID>("SpriteAtlas", out var atlas)) classes.Add(atlas);

        var manager = new AssetsManager { UseTemplateFieldCache = true, UseRefTypeManagerCache = true };
        var rows = new List<AssetRow>();
        int thumbs = 0;
        foreach (var dir in dirs)
        {
            var dirPath = Path.Combine(contentDir, dir);
            if (!Directory.Exists(dirPath)) continue;
            var bundles = Directory.GetFiles(dirPath, "*.bundle", SearchOption.AllDirectories)
                .OrderBy(p => p, StringComparer.Ordinal);
            int seen = 0;
            foreach (var bundlePath in bundles)
            {
                seen++;
                ScanBundle(manager, bundlePath, contentDir, dir, wanted, rows, outDir, ref thumbs);
                if (seen % 200 == 0) Console.WriteLine($"{dir}: {seen} bundles, {rows.Count} assets, {thumbs} thumbs");
            }
            Console.WriteLine($"{dir}: {seen} bundles");
        }
        WriteSqlite(Path.Combine(outDir, "assets.sqlite"), rows);
        Console.WriteLine($"assets: {rows.Count}, thumbnails: {thumbs} -> {outDir}");
        manager.UnloadAll(true);
        return 0;
    }

    private static void ScanBundle(AssetsManager manager, string bundlePath, string contentDir, string dir,
        HashSet<long> wanted, List<AssetRow> rows, string outDir, ref int thumbs)
    {
        var bundle = manager.LoadBundleFile(bundlePath, true);
        var assetsFile = manager.LoadAssetsFileFromBundle(bundle, 0, false);
        string bundleRel = Path.GetRelativePath(contentDir, bundlePath);
        foreach (var klass in Classes)
        {
            foreach (var asset in assetsFile.file.GetAssetsOfType(klass))
            {
                var baseField = manager.GetBaseField(assetsFile, asset);
                string name = baseField?["m_Name"]?.AsString ?? "";
                if (string.IsNullOrEmpty(name)) continue;
                bool isTexture = klass == AssetClassID.Texture2D;
                long id = isTexture && long.TryParse(name, out var parsed) ? parsed : -1;
                // textures: only the ids the studio cares about, plus everything in Picto
                if (isTexture && id < 0 && !dir.StartsWith("Picto", StringComparison.Ordinal)) continue;

                int width = 0, height = 0;
                string format = "";
                string thumb = "";
                if (isTexture)
                {
                    if (baseField is null) continue;
                    width = baseField["m_Width"]?.AsInt ?? 0;
                    height = baseField["m_Height"]?.AsInt ?? 0;
                    format = baseField["m_TextureFormat"]?.AsString ?? "";
                    thumb = MakeThumb(manager, assetsFile, baseField, bundleRel, name, outDir);
                    if (thumb != "") thumbs++;
                }
                rows.Add(new AssetRow(asset.PathId, klass.ToString(), name, bundleRel, width, height, format, thumb));
            }
        }
        manager.UnloadBundleFile(bundle);
    }

    // Decodes a texture and writes a <=256px PNG; returns the relative thumb path or "".
    private static string MakeThumb(AssetsManager manager, AssetsFileInstance assetsFile,
        AssetTypeValueField baseField, string bundleRel, string name, string outDir)
    {
        try
        {
            var tex = TextureFile.ReadTextureFile(baseField);
            var raw = tex.FillPictureData(assetsFile);
            if (raw == null || raw.Length == 0) return "";
            var pixels = TextureFile.DecodeManagedData(raw, (TextureFormat)tex.m_TextureFormat, tex.m_Width, tex.m_Height, false, null);
            if (pixels == null || pixels.Length < tex.m_Width * tex.m_Height * 4) return "";
            (int w, int h) = Downscale(tex.m_Width, tex.m_Height);
            var small = Nearest(pixels, tex.m_Width, tex.m_Height, w, h);
            string safe = Regex.Replace(name, "[^A-Za-z0-9_.-]", "_");
            string rel = $"thumbs/{Path.GetFileNameWithoutExtension(bundleRel)}_{safe}.png";
            File.WriteAllBytes(Path.Combine(outDir, rel), Png.Encode(small, w, h));
            return rel;
        }
        catch
        {
            return "";
        }
    }

    private static (int, int) Downscale(int w, int h)
    {
        if (w <= ThumbMax && h <= ThumbMax) return (w, h);
        double scale = (double)ThumbMax / Math.Max(w, h);
        return (Math.Max(1, (int)(w * scale)), Math.Max(1, (int)(h * scale)));
    }

    private static byte[] Nearest(byte[] src, int sw, int sh, int dw, int dh)
    {
        var dst = new byte[dw * dh * 4];
        for (int y = 0; y < dh; y++)
        {
            int sy = Math.Min(sh - 1, y * sh / dh);
            for (int x = 0; x < dw; x++)
            {
                int sx = Math.Min(sw - 1, x * sw / dw);
                Buffer.BlockCopy(src, (sy * sw + sx) * 4, dst, (y * dw + x) * 4, 4);
            }
        }
        return dst;
    }

    private static void WriteSqlite(string path, List<AssetRow> rows)
    {
        if (File.Exists(path)) File.Delete(path);
        using var db = new SqliteConnection($"Data Source={path}");
        db.Open();
        using var tx = db.BeginTransaction();
        using (var create = db.CreateCommand())
        {
            create.Transaction = tx;
            create.CommandText = """
                CREATE TABLE assets (
                    rowid INTEGER PRIMARY KEY AUTOINCREMENT,
                    path_id INTEGER NOT NULL,
                    class TEXT NOT NULL,
                    name TEXT NOT NULL,
                    bundle TEXT NOT NULL,
                    width INTEGER, height INTEGER, format TEXT,
                    thumb TEXT NOT NULL DEFAULT '');
                CREATE INDEX assets_name ON assets(name);
                CREATE INDEX assets_class ON assets(class);
                """;
            create.ExecuteNonQuery();
        }
        using var ins = db.CreateCommand();
        ins.Transaction = tx;
        ins.CommandText = "INSERT INTO assets (path_id, class, name, bundle, width, height, format, thumb) VALUES ($p, $c, $n, $b, $w, $h, $f, $t)";
        ins.Parameters.AddWithValue("$p", 0L);
        ins.Parameters.AddWithValue("$c", "");
        ins.Parameters.AddWithValue("$n", "");
        ins.Parameters.AddWithValue("$b", "");
        ins.Parameters.AddWithValue("$w", 0);
        ins.Parameters.AddWithValue("$h", 0);
        ins.Parameters.AddWithValue("$f", "");
        ins.Parameters.AddWithValue("$t", "");
        foreach (var r in rows)
        {
            ins.Parameters["$p"].Value = r.PathId;
            ins.Parameters["$c"].Value = r.Class;
            ins.Parameters["$n"].Value = r.Name;
            ins.Parameters["$b"].Value = r.Bundle;
            ins.Parameters["$w"].Value = r.Width;
            ins.Parameters["$h"].Value = r.Height;
            ins.Parameters["$f"].Value = r.Format;
            ins.Parameters["$t"].Value = r.Thumb;
            ins.ExecuteNonQuery();
        }
        tx.Commit();
    }

    private record AssetRow(long PathId, string Class, string Name, string Bundle, int Width, int Height, string Format, string Thumb);
}

// Minimal PNG writer (same as tools/sprite-export): RGBA pixels -> PNG bytes by hand.
internal static class Png
{
    public static byte[] Encode(byte[] rgba, int width, int height)
    {
        var stride = width * 4 + 1;
        var raw = new byte[height * stride];
        for (int y = 0; y < height; y++)
            Buffer.BlockCopy(rgba, y * width * 4, raw, y * stride + 1, width * 4);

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

    private static byte[] Ihdr(int width, int height)
    {
        var buf = new byte[13];
        Buffer.BlockCopy(Be32((uint)width), 0, buf, 0, 4);
        Buffer.BlockCopy(Be32((uint)height), 0, buf, 4, 4);
        buf[8] = 8; buf[9] = 6;
        return buf;
    }

    private static uint Adler(byte[] data)
    {
        uint a = 1, b = 0;
        foreach (var c in data)
        {
            a = (a + c) % 65521;
            b = (b + c) % 65521;
        }
        return (a << 16) | b;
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
            for (int i = 0; i < 8; i++)
                crc = (crc & 1) != 0 ? 0xEDB88320u ^ (crc >> 1) : crc >> 1;
        }
        return ~crc;
    }
}