using AssetsTools.NET;
using AssetsTools.NET.Extra;
using Microsoft.Data.Sqlite;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

// Extracts, from a local Dofus 3 client:
//   - one table per data class: every `*Data` entry of every Content/Data/*.asset.bundle
//     root (maps, sub_areas, items, interactives, collectables, ...), so our own database
//     is built from the client alone; arrays go into child tables (<table>_<field>).
//   - i18n: every Content/I18n/*.bin as (language, id, text).
//   - interactions: the interactive elements of every map (cellId, interactiveId, gfxId).
//   - farm_cells: the cells flagged farmCell in a map's cellsData (not the harvest signal).
//   - the views `maps`, `resources` and `resource_subarea_counts` on top of the raw tables,
//     which is what the bot queries: harvestable resources with localized names and their
//     expected per-sub-area distribution (used by the gfxId -> resource matcher).
// Usage: map-extractor <contentDir> <outputSqlite> [--limit N]
public static class Program
{
    // 3.7 renamed the interactive classes and their id field; old bundles keep the old names
    private static readonly Dictionary<string, string> InteractionIdFieldByClass = new()
    {
        ["ClientInteractiveAnimatedElementTransform"] = "m_interactionId",
        ["ClientInteractiveMapAnimatedElement"] = "<interactiveId>k__BackingField",
    };

    // The views the bot reads, on top of the raw client tables.
    private const string Views = """
        CREATE VIEW maps AS
            SELECT id AS map_id, world_map, pos_x, pos_y, sub_area_id
            FROM map_information;
        CREATE VIEW resources AS
            SELECT DISTINCT i.id AS item_id, en.text AS name_en, fr.text AS name_fr
            FROM item i
            JOIN sub_area_harvestables h ON h.value = i.id
            LEFT JOIN i18n en ON en.id = i.name_id AND en.language = 'en'
            LEFT JOIN i18n fr ON fr.id = i.name_id AND fr.language = 'fr';
        CREATE VIEW resource_subarea_counts AS
            SELECT i.id AS item_id,
                   json_extract(a.json, '$.values[0]') AS sub_area_id,
                   json_extract(a.json, '$.values[1]') AS "count"
            FROM item_resources_by_subarea a
            JOIN item i ON i.rowid = a.parent_rowid
            WHERE json_extract(a.json, '$.values[1]') > 0;
        """;

    public static int Main(string[] args)
    {
        if (args.Length < 2)
        {
            Console.Error.WriteLine("usage: map-extractor <contentDir> <outputSqlite> [--limit N]");
            return 1;
        }
        var contentDir = args[0];
        var outputPath = args[1];
        int limit = int.MaxValue;
        for (int i = 2; i < args.Length - 1; i++)
            if (args[i] == "--limit") limit = int.Parse(args[i + 1]);

        var manager = new AssetsManager
        {
            UseTemplateFieldCache = true,
            UseRefTypeManagerCache = true,
            UseMonoTemplateFieldCache = true,
        };

        var tables = new Dictionary<string, Table>(StringComparer.Ordinal);
        var interactions = new List<InteractionRow>();
        var farmCells = new List<FarmCellRow>();

        ExtractDataRoots(manager, Path.Combine(contentDir, "Data"), tables);
        Console.WriteLine($"data roots: {tables.Count} tables");

        ExtractI18n(Path.Combine(contentDir, "I18n"), tables);
        Console.WriteLine($"i18n: {tables["i18n"].Rows.Count} entries");

        var mapDataDir = Path.Combine(contentDir, "Map", "Data");
        var bundles = Directory.GetFiles(mapDataDir, "mapdata_assets_world_*.bundle")
            .OrderBy(p => Path.GetFileName(p), StringComparer.Ordinal)
            .Take(limit)
            .ToList();
        Console.WriteLine($"reading {bundles.Count} map bundles");
        foreach (var bundlePath in bundles)
        {
            var worldId = int.Parse(Regex.Match(Path.GetFileName(bundlePath), @"\d+").Value);
            ExtractMapBundle(manager, bundlePath, worldId, interactions, farmCells);
        }
        Console.WriteLine($"interactions: {interactions.Count}, farm_cells: {farmCells.Count}");

        WriteSqlite(outputPath, tables, interactions, farmCells);
        Console.WriteLine($"wrote {outputPath}");
        manager.UnloadAll(true);
        return 0;
    }

    private static void ExtractDataRoots(AssetsManager manager, string dataDir, Dictionary<string, Table> tables)
    {
        foreach (var bundlePath in Directory.GetFiles(dataDir, "data_assets_*.asset.bundle").Order(StringComparer.Ordinal))
        {
            var bundle = manager.LoadBundleFile(bundlePath, true);
            var assetsFile = manager.LoadAssetsFileFromBundle(bundle, 0, false);
            foreach (var mono in assetsFile.file.GetAssetsOfType(AssetClassID.MonoBehaviour))
            {
                var baseField = manager.GetBaseField(assetsFile, mono);
                var registry = baseField["references"]?.Value?.AsManagedReferencesRegistry;
                if (registry == null) continue;
                foreach (var r in registry.references)
                {
                    if (r.data == null) continue;
                    ReadEntryFields(r.data, out var scalars, out var arrays);
                    var table = GetTable(tables, TableName(r.type.ClassName), "rowid");
                    table.EnsureColumns(scalars.Keys);
                    // the child tables point at their parent entry by this same rowid
                    long rowid = table.Rows.Count + 1;
                    table.Rows.Add(BuildRow(table, scalars, rowid));
                    foreach (var (field, elements) in arrays)
                        AddArrayChild(tables, table.Name, rowid, field, elements);
                }
            }
            manager.UnloadBundleFile(bundle);
        }
    }

    // Reads the scalar fields and the array fields of one data entry.
    private static void ReadEntryFields(AssetTypeValueField data,
        out Dictionary<string, object?> scalars, out List<(string Field, List<AssetTypeValueField> Elements)> arrays)
    {
        scalars = new Dictionary<string, object?>(StringComparer.Ordinal);
        arrays = new List<(string, List<AssetTypeValueField>)>();
        foreach (var f in data.Children)
        {
            if (TryReadScalar(f, out var value)) scalars[ColumnName(f.FieldName)] = value;
            else if (f.Value?.ValueType == AssetValueType.Array || ArrayElements(f).Count > 0) arrays.Add((f.FieldName, ArrayElements(f)));
            // an empty list still gets a child table so the views have something to read
            else if (f.Children.Any(c => c.FieldName == "Array")) arrays.Add((f.FieldName, ArrayElements(f)));
            // ManagedReference / registry fields point to other data entries: no value to read.
        }
    }

    // A list field goes into a child table: int-valued elements in a "value" column,
    // anything richer (nested lists, pairs) as JSON, which the views read back with json_extract.
    private static void AddArrayChild(Dictionary<string, Table> tables, string owner, long rowid,
        string field, List<AssetTypeValueField> elements)
    {
        bool allScalar = elements.Count > 0 && elements.All(e => TryReadScalar(e, out _));
        var child = GetTable(tables, $"{owner}_{ColumnName(field)}", "parent_rowid", "ordinal", allScalar ? "value" : "json");
        for (int i = 0; i < elements.Count; i++)
        {
            if (allScalar)
            {
                TryReadScalar(elements[i], out object? value);
                child.Rows.Add(new object?[] { rowid, i, value });
            }
            else child.Rows.Add(new object?[] { rowid, i, ToJson(elements[i]) });
        }
    }

    private static void WriteSqlite(string outputPath, Dictionary<string, Table> tables,
        List<InteractionRow> interactions, List<FarmCellRow> farmCells)
    {
        if (File.Exists(outputPath)) File.Delete(outputPath);
        using var db = new SqliteConnection($"Data Source={outputPath}");
        db.Open();
        using (var tx = db.BeginTransaction())
        {
            foreach (var t in tables.Values)
            {
                using var create = db.CreateCommand();
                create.Transaction = tx;
                create.CommandText = t.CreateSql();
                create.ExecuteNonQuery();
                // the entries' own id is what the bot and the views join on
                var indexed = new List<string> { "id", "parent_rowid", "value" };
                if (t.Name == "i18n") indexed.Add("language|id");  // the resources view joins i18n on (language, id)
                foreach (var col in indexed.Where(c => c.Contains('|') || t.Columns.Contains(c)))
                {
                    var columns = col.Split('|');
                    if (!columns.All(t.Columns.Contains)) continue;
                    using var index = db.CreateCommand();
                    index.Transaction = tx;
                    index.CommandText = $"CREATE INDEX {t.Name}_{string.Join("_", columns)} ON {t.Name}({string.Join(", ", columns.Select(c => $"\"{c}\""))});";
                    index.ExecuteNonQuery();
                }
                InsertRows(db, tx, t);
            }
            InsertRowGroups(db, tx, interactions, farmCells);
            using var views = db.CreateCommand();
            views.Transaction = tx;
            views.CommandText = Views;
            views.ExecuteNonQuery();
            tx.Commit();
        }
    }

    private static void InsertRows(SqliteConnection db, SqliteTransaction tx, Table table)
    {
        using var ins = db.CreateCommand();
        ins.Transaction = tx;
        var names = table.Columns.Select((c, i) => (Col: $"\"{c}\"", Param: $"$c{i}")).ToList();
        ins.CommandText = $"INSERT INTO {table.Name} ({string.Join(", ", names.Select(n => n.Col))}) " +
            $"VALUES ({string.Join(", ", names.Select(n => n.Param))})";
        foreach (var n in names) ins.Parameters.Add(n.Param, SqliteType.Text);
        foreach (var row in table.Rows)
        {
            for (int i = 0; i < names.Count; i++)
                ins.Parameters[names[i].Param].Value = row[i] ?? DBNull.Value;
            ins.ExecuteNonQuery();
        }
    }

    private static void InsertRowGroups(SqliteConnection db, SqliteTransaction tx,
        List<InteractionRow> interactions, List<FarmCellRow> farmCells)
    {
        using var createInt = db.CreateCommand();
        createInt.Transaction = tx;
        createInt.CommandText = "CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER); " +
            "CREATE TABLE farm_cells (map_id INTEGER, cell_id INTEGER); " +
            "CREATE INDEX idx_interactions_map ON interactions(map_id); " +
            "CREATE INDEX idx_farm_cells_map ON farm_cells(map_id);";
        createInt.ExecuteNonQuery();

        using var insInt = db.CreateCommand();
        insInt.Transaction = tx;
        insInt.CommandText = "INSERT INTO interactions VALUES ($map, $world, $cell, $iid, $gfx)";
        insInt.Parameters.AddWithValue("$map", 0);
        insInt.Parameters.AddWithValue("$world", 0);
        insInt.Parameters.AddWithValue("$cell", 0);
        insInt.Parameters.AddWithValue("$iid", 0);
        insInt.Parameters.AddWithValue("$gfx", 0);
        foreach (var r in interactions)
        {
            insInt.Parameters["$map"].Value = r.MapId;
            insInt.Parameters["$world"].Value = r.WorldId;
            insInt.Parameters["$cell"].Value = (object?)r.CellId ?? DBNull.Value;
            insInt.Parameters["$iid"].Value = (object?)r.InteractionId ?? DBNull.Value;
            insInt.Parameters["$gfx"].Value = (object?)r.GfxId ?? DBNull.Value;
            insInt.ExecuteNonQuery();
        }

        using var insFarm = db.CreateCommand();
        insFarm.Transaction = tx;
        insFarm.CommandText = "INSERT INTO farm_cells VALUES ($map, $cell)";
        insFarm.Parameters.AddWithValue("$map", 0);
        insFarm.Parameters.AddWithValue("$cell", 0);
        foreach (var r in farmCells)
        {
            insFarm.Parameters["$map"].Value = r.MapId;
            insFarm.Parameters["$cell"].Value = r.CellId;
            insFarm.ExecuteNonQuery();
        }
    }

    private static object?[] BuildRow(Table table, Dictionary<string, object?> values, long rowid)
    {
        var row = new object?[table.Columns.Count];
        for (int i = 0; i < table.Columns.Count; i++)
            row[i] = table.Columns[i] == "rowid" ? rowid : values.GetValueOrDefault(table.Columns[i]);
        return row;
    }

    private static Table GetTable(Dictionary<string, Table> tables, string name, params string[] columns)
    {
        if (!tables.TryGetValue(name, out var table))
        {
            table = new Table { Name = name };
            table.EnsureColumns(columns);
            tables[name] = table;
        }
        return table;
    }

    // SubAreaData -> sub_area, and the child tables are named after it.
    private static string TableName(string className)
    {
        var name = className.EndsWith("Data") ? className[..^4] : className;
        return ColumnName(name);
    }

    // <interactiveId>k__BackingField style names are not usable as-is.
    private static string ColumnName(string field)
    {
        var cleaned = Regex.Replace(field, "<|>k__BackingField$", "");
        cleaned = Regex.Replace(cleaned, "[^A-Za-z0-9_]", "_");
        return Regex.Replace(cleaned, "(?<!^)([A-Z])", "_$1").TrimStart('_').ToLowerInvariant();
    }

    private static bool TryReadScalar(AssetTypeValueField field, out object? value)
    {
        value = null;
        if (field.Value == null) return false;
        switch (field.Value.ValueType)
        {
            case AssetValueType.Int8 or AssetValueType.Int16 or AssetValueType.Int32:
                value = field.AsInt; return true;
            case AssetValueType.UInt8 or AssetValueType.UInt16 or AssetValueType.UInt32:
                value = (long)field.AsUInt; return true;
            case AssetValueType.Int64:
                value = field.AsLong; return true;
            case AssetValueType.UInt64:
                value = (long)field.AsULong; return true;
            case AssetValueType.Float:
                value = field.AsFloat; return true;
            case AssetValueType.Double:
                value = field.AsDouble; return true;
            case AssetValueType.String:
                value = field.AsString; return true;
            default:
                return false;
        }
    }

    // Any value that is not a plain scalar (nested lists in particular) is kept as JSON.
    private static string ToJson(AssetTypeValueField field)
    {
        if (TryReadScalar(field, out var scalar))
            return scalar switch
            {
                string s => JsonSerializer.Serialize(s),
                float f => f.ToString(System.Globalization.CultureInfo.InvariantCulture),
                _ => scalar.ToString() ?? "null",
            };
        // a list field is a struct wrapping one "Array" child: render it as a JSON array
        if (field.Children.Count == 1 && field.Children[0].FieldName == "Array")
            return "[" + string.Join(",", ArrayElements(field).Select(ToJson)) + "]";
        if (field.Children.Count > 0)
            return "{" + string.Join(",", field.Children
                .Where(c => c.Value?.ValueType != AssetValueType.ManagedReferencesRegistry)
                .Select(c => $"{JsonSerializer.Serialize(ColumnName(c.FieldName))}:{ToJson(c)}")) + "}";
        return "null";
    }

    // Parses every I18n/<lang>.bin: skip 3 bytes, uint32 count, then per entry
    // uint32 id + uint32 absolute string offset; at the offset a varint length + UTF-8 string.
    private static void ExtractI18n(string i18nDir, Dictionary<string, Table> tables)
    {
        var table = GetTable(tables, "i18n", "rowid", "language", "id", "text");
        if (!Directory.Exists(i18nDir)) return;
        foreach (var path in Directory.GetFiles(i18nDir, "*.bin").Order(StringComparer.Ordinal))
        {
            var language = Path.GetFileNameWithoutExtension(path);
            var bytes = File.ReadAllBytes(path);
            if (bytes.Length < 7) continue;
            int offset = 3;
            int count = BitConverter.ToInt32(bytes, offset);
            offset += 4;
            long rowid = table.Rows.Count + 1;
            for (int i = 0; i < count && offset + 8 <= bytes.Length; i++)
            {
                long id = BitConverter.ToInt32(bytes, offset);
                offset += 4;
                int strOffset = BitConverter.ToInt32(bytes, offset);
                offset += 4;
                int len = 0, shift = 0, o = strOffset;
                while (o < bytes.Length)
                {
                    byte c = bytes[o];
                    o++;
                    len |= (c & 0x7f) << shift;
                    if ((c & 0x80) != 0) shift += 7;
                    else break;
                }
                if (o + len > bytes.Length) continue;
                table.Rows.Add(new object?[] { rowid++, language, id, Encoding.UTF8.GetString(bytes, o, len) });
            }
        }
    }

    private static long? ReadInt(AssetTypeValueField data, string fieldName)
    {
        var field = data.Children.FirstOrDefault(c => c.FieldName == fieldName);
        if (field?.Value == null) return null;
        return field.Value.ValueType switch
        {
            AssetValueType.Int8 or AssetValueType.Int16 or AssetValueType.Int32 => field.AsInt,
            AssetValueType.UInt8 or AssetValueType.UInt16 or AssetValueType.UInt32 => field.AsUInt,
            AssetValueType.Int64 => field.AsLong,
            AssetValueType.UInt64 => (long)field.AsULong,
            _ => null,
        };
    }

    // Finds the "Array" wrapper of a list field and returns its element fields.
    private static List<AssetTypeValueField> ArrayElements(AssetTypeValueField? listField)
    {
        if (listField == null) return new List<AssetTypeValueField>();
        var arr = listField.Children.FirstOrDefault(c => c.FieldName == "Array");
        return arr?.Children ?? new List<AssetTypeValueField>();
    }

    private static void ExtractMapBundle(AssetsManager manager, string bundlePath, int worldId,
        List<InteractionRow> interactions, List<FarmCellRow> farmCells)
    {
        var bundle = manager.LoadBundleFile(bundlePath, true);
        var assetsFile = manager.LoadAssetsFileFromBundle(bundle, 0, false);
        foreach (var mono in assetsFile.file.GetAssetsOfType(AssetClassID.MonoBehaviour))
        {
            var baseField = manager.GetBaseField(assetsFile, mono);
            var nameMatch = Regex.Match(baseField["m_Name"]?.AsString ?? "", @"\d+");
            if (!nameMatch.Success) continue;
            var mapId = long.Parse(nameMatch.Value);

            var registry = baseField["references"]?.Value?.AsManagedReferencesRegistry;
            if (registry != null)
            {
                foreach (var r in registry.references)
                {
                    if (r.data == null || !InteractionIdFieldByClass.TryGetValue(r.type.ClassName, out var idField))
                        continue;
                    interactions.Add(new InteractionRow(
                        mapId, worldId,
                        ReadInt(r.data, "cellId"),
                        ReadInt(r.data, idField),
                        ReadInt(r.data, "gfxId")));
                }
            }

            var cellsData = baseField["cellsData"];
            if (cellsData != null)
                CollectFarmCells(cellsData, mapId, farmCells);
        }
        manager.UnloadBundleFile(bundle);
    }

    // Recursively find cell items (nodes carrying both cellNumber and farmCell) under cellsData.
    private static void CollectFarmCells(AssetTypeValueField node, long mapId, List<FarmCellRow> farmCells)
    {
        bool isCell = node.Children.Any(c => c.FieldName == "cellNumber")
                      && node.Children.Any(c => c.FieldName == "farmCell");
        if (isCell)
        {
            var cellNumber = ReadInt(node, "cellNumber");
            var farmCell = ReadInt(node, "farmCell");
            if (cellNumber.HasValue && farmCell is > 0)
                farmCells.Add(new FarmCellRow(mapId, cellNumber.Value));
            return;
        }
        foreach (var c in node.Children)
            CollectFarmCells(c, mapId, farmCells);
    }
}

public record InteractionRow(long MapId, int WorldId, long? CellId, long? InteractionId, long? GfxId);
public record FarmCellRow(long MapId, long CellId);

// A client data table: one row per data entry, one column per field it carries.
public sealed class Table
{
    public string Name { get; init; } = "";
    public List<string> Columns { get; } = new();
    public List<object?[]> Rows { get; } = new();

    public void EnsureColumns(IEnumerable<string> names)
    {
        foreach (var n in names)
            if (!Columns.Contains(n)) Columns.Add(n);
    }

    public string CreateSql()
    {
        // field names such as `order` are SQLite keywords, so every name gets quoted
        var cols = Columns.Select(c => c == "rowid" ? "\"rowid\" INTEGER PRIMARY KEY" : $"\"{c}\"");
        return $"CREATE TABLE {Name} ({string.Join(", ", cols)});";
    }
}
