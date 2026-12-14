using System;
using System.Collections.Generic;
using System.Globalization;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
using static ABPlayer.CatalogWidgets;

namespace ABPlayer
{
    public sealed partial class CatalogHomeView
    {
        const float FolderRowHeight = 86f;
        FolderCells folderCells;

        // Share the scroll controller and input handling, never the library's
        // card pool. No artwork, recommendations or thumbnail requests here.
        void ConfigureBrowserCells()
        {
            BaseLoopScrollDataSource source = cells;
            if (InPhotos) source = photoCells ??= new PhotoCells(this);
            else if (InPcFolders) source = folderCells ??= new FolderCells(this);
            if (Grid.prefabSource != source)
            {
                Grid.ClearCells();
                Grid.prefabSource = source;
                Grid.dataSource = source;
            }
            if (InPhotos)
            {
                layout.constraintCount = 4;
                layout.spacing = new Vector2(24, 22);
                layout.cellSize = new Vector2((Style.panel.x - 2 * (Style.gridInset + Style.cellInset) - 72) / 4, 310);
                return;
            }
            layout.constraintCount = InPcFolders ? 1 : ActiveColumns;
            layout.spacing = InPcFolders ? new Vector2(0f, 9f) : new Vector2(ActiveGutter, Style.rowGap);
            layout.cellSize = InPcFolders
                ? new Vector2(Style.panel.x - 2 * (Style.gridInset + Style.cellInset), FolderRowHeight)
                : new Vector2(ActiveCellWidth, ActiveCoverHeight + Style.captionHeight);
        }

        void BackToParentFolder()
        {
            if (!InPcFolders || State.Folders.IsRoot) return;
            State.Invalidate();
            State.Offset = State.Folders.Up();
            Show();
        }

        void BuildFolderToolbar(float y, float height, float reserve)
        {
            if (photo != null) return;
            float left = Style.inset, right = Style.panel.x - Style.inset - reserve;
            At(header, "视频查看", () => SwitchFolderTab(AvmFolderBrowser.Tab), left, y, 132, height, !InPhotos && !InPcRecent);
            At(header, "图片查看", () => SwitchFolderTab(AvmFolderBrowser.Photos), left + 146, y, 132, height, InPhotos);
            At(header, "最近播放", () => SwitchFolderTab(AvmFolderBrowser.Recent), left + 292, y, 132, height, InPcRecent);
            left += 446;

            float x = Style.gridInset + Style.cellInset, w = Style.panel.x - x * 2;
            if (InPcRecent)
            {
                var recentPath = PanelText(header, "Folder path", "PC 文件夹  /  最近播放", Style.headingSize, Style.ink);
                recentPath.font = Style.cardTemplate.Title.font;
                Box(recentPath.rectTransform, left, y - 4, right - left - 166, height + 8);
                if (State.Items.Count > 0)
                {
                    At(header, "清空记录", () => Confirm(
                        "清空 PC 文件夹最近播放记录？\n仅清理头显本地记录，不影响电脑原文件与 AVM 片匣历史。",
                        () =>
                        {
                            Repository.ClearPcFolderRecent();
                            UpdateCached();
                            DrawGrid(false);
                            Clear(header);
                            BuildToolbar();
                            Feedback("已清空 PC 文件夹最近播放");
                        }), right - 140, y, 140, height);
                }
                Column("Name", $"名称    ·    共 {State.Items.Count} 条（仅记录头显本地播放的 PC 文件夹视频）", 100, w - 560);
                Column("Type", "类型", w - 422, 168);
                Column("Size", "大小", w - 220, 186);
                return;
            }

            var folders = State.Folders ??= new AvmFolderBrowser(InPhotos);
            if (!folders.IsRoot)
            {
                At(header, "上一级", BackToParentFolder, left, y, 112, height);
                left += 126;
                At(header, "根目录", () => { State.Invalidate(resetCollection: true); Show(); }, left, y, 112, height);
                left += 132;
            }
            var path = PanelText(header, "Folder path", folders.Caption, Style.headingSize, Style.ink);
            path.font = Style.cardTemplate.Title.font;
            Box(path.rectTransform, left, y - 4, right - left - 534, height + 8);
            At(header, "刷新", () => { if (!State.Loading) Reload(); }, right - 105, y, 105, height);
            if (folders.HasPrevious)
                At(header, "上一页", () => ChangePage(-1), right - 518, y, 116, height);
            if (State.Loaded && folders.HasNext)
                At(header, "下一页", () => ChangePage(1), right - 246, y, 116, height);
            var pages = PanelText(header, "Page", State.Loaded ? $"{folders.PageNumber} / {folders.PageCount}" : "",
                Style.labelSize, Style.muted, true);
            Box(pages.rectTransform, right - 402, y, 156, height);

            string count = State.Loaded ? $"名称    ·    共 {folders.Total} 项" : "名称";
            if (State.Loaded && folders.Scanning) count += "    ·    正在扫描，稍后刷新";
            if (InPhotos)
                Column("Photos", State.Loaded ? $"共 {folders.Total} 项    ·    打开图片后可切换电脑 3D / 端侧 3D" : "图片查看", 0, w);
            else
            {
                Column("Name", count, 100, w - 560);
                Column("Type", "类型", w - 422, 168);
                Column("Size", "大小", w - 220, 186);
            }

            void SwitchFolderTab(string tab)
            {
                if (!InPcFolders || tab == State.Tab) return;
                Remember();
                tabs[Source] = tab;
                EnsureState();
                Show();
            }

            void Column(string id, string text, float position, float width)
            {
                var label = PanelText(header, id, text, Style.labelSize, Style.muted);
                Box(label.rectTransform, x + position, 102, width, height);
            }
            void ChangePage(int direction)
            {
                if (InPcFolders && !State.Loading && folders.ChangePage(direction)) Reload();
            }
        }

        sealed class FolderCells : BaseLoopScrollDataSource
        {
            sealed class Row
            {
                public CatalogMedia Item;
                public RectTransform Folder;
                public TMP_Text File, Name, Kind, Size;
            }
            readonly Dictionary<Transform, Row> rows = new();
            readonly CatalogHomeView home;
            public FolderCells(CatalogHomeView owner) : base(owner, null, owner.pool) => home = owner;

            public override GameObject GetObject(int index)
            {
                if (pool.Count != 0) return base.GetObject(index);
                float width = home.layout.cellSize.x;
                var row = new Row();
                var root = Rect(parentPool, "PC entry");
                var surface = RoundedSurface(root, new Color(1, 1, 1, .08f), 16);
                var button = AttachButton(root, surface);
                var hover = root.gameObject.AddComponent<ButtonHoverColorEffect>();
                hover.normalColor = surface.color;
                hover.hoverColor = new Color(1, 1, 1, .21f);
                hover.fadeDuration = .1f;
                button.onClick.AddListener(() => { if (home.InPcFolders && row.Item != null) home.Open(row.Item); });
                row.Folder = Rect(root, "Directory");
                Box(row.Folder, 28, 21, 44, 44);
                FolderGlyph(row.Folder, 44, new Color(1, .78f, .34f));
                row.File = Label("Video", 28, 44, 29);
                row.File.alignment = TextAlignmentOptions.Center;
                row.File.text = "▶";
                row.Name = Label("Name", 100, width - 560, home.Style.titleSize + 4);
                row.Name.font = home.Style.cardTemplate.Title.font;
                row.Kind = Label("Type", width - 422, 168, home.Style.labelSize);
                row.Size = Label("Size", width - 220, 186, home.Style.labelSize);
                row.Kind.color = row.Size.color = home.Style.muted;
                rows.Add(root, row);
                return root.gameObject;

                TMP_Text Label(string id, float x, float w, float size)
                {
                    var label = PanelText(root, id, "", size, home.Style.ink);
                    Box(label.rectTransform, x, 0, w, FolderRowHeight);
                    return label;
                }
            }

            public override void ProvideData(Transform cell, int index)
            {
                var row = rows[cell];
                var item = row.Item = home.State.Items[index];
                bool folder = item.Group == AvmFolderBrowser.Tab;
                cell.name = folder ? "PC folder " + index : "PC file " + index;
                row.Folder.gameObject.SetActive(folder);
                row.File.gameObject.SetActive(!folder);
                row.Name.text = item.Title;
                int dot = item.Title.LastIndexOf('.');
                row.Kind.text = folder ? "文件夹" : dot < 0 ? "视频" : item.Title.Substring(dot + 1).ToUpperInvariant();
                row.Size.text = folder ? (item.FolderOffline ? "磁盘离线" : "") : FormatSize(item.FileBytes);
            }

            public override void ReturnObject(Transform cell)
            {
                rows[cell].Item = null;
                base.ReturnObject(cell);
            }

            static string FormatSize(long bytes)
            {
                if (bytes <= 0) return "";
                if (bytes >= 1_000_000_000) return (bytes / 1e9).ToString("0.##", CultureInfo.InvariantCulture) + " GB";
                if (bytes >= 1_000_000) return (bytes / 1e6).ToString("0.##", CultureInfo.InvariantCulture) + " MB";
                if (bytes >= 1000) return (bytes / 1e3).ToString("0.#", CultureInfo.InvariantCulture) + " KB";
                return bytes + " B";
            }
        }
    }
}
