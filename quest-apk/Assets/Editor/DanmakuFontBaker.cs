using System;
using System.Collections.Generic;
using System.Text;
using TMPro;
using UnityEditor;
using UnityEngine;
using UnityEngine.TextCore.LowLevel;

namespace ABPlayer.Editor
{
    /// <summary>
    /// Bakes a Static 2048x2048 32pt SDFAA TMP_FontAsset at Assets/Resources/DanmakuFont.asset
    /// from Assets/Resources/CatalogChinese.otf containing ASCII, common CJK punctuation/symbols,
    /// basic kana, high-frequency danmaku kanji, and GB2312 Level-1 Simplified Chinese characters
    /// (&gt;= 3,000 glyphs packed into a single 2048x2048 atlas texture).
    /// Run via menu "ABPlayer/Bake Danmaku Font Asset" or Unity -executeMethod ABPlayer.Editor.DanmakuFontBaker.BakeDanmakuFontAsset.
    /// </summary>
    public static class DanmakuFontBaker
    {
        const string SourceFontPath = "Assets/Resources/CatalogChinese.otf";
        const string OutputAssetPath = "Assets/Resources/DanmakuFont.asset";
        const int SamplingPointSize = 30;
        const int AtlasPadding = 3;
        const int AtlasSize = 2048;
        const int MinExpectedGlyphs = 3000;

        // Priority high-frequency Chinese & Bilibili danmaku vocabulary packed first so even if
        // 2048x2048 fills before the entire GB2312 tail, the hottest characters are guaranteed in atlas 0.
        const string PriorityChineseChars =
            "的一是不了在人有我他这个们中来上大为和国地到以说时要就出会可也你对生能而子那得于着下自之年过发后作里用道行所然家种事成方多经么去法学如都同现当没动面起看定天分还进好小部其些主样理心她本前开但因只从想实日军者意无力它与长把机十民第公此已工使情明性知全三又关点正业外将两高间由问很最重并物手应战向头文体政美相见被利什二等产或新己制身果加西斯月话合回特代内信表化老给世位次度门任常先海通教儿原东声提立及比员解水名真论处走义各入几口认条平系气题活尔更别打女变四神总何电数安少报才结反受目太量再感建务做接必场件计管期市直德资命山金指克许统区保至队形社便空决治展马科司五基眼书非则听白却界达光放强即像难且权思王象完设式色路记南品住告类求据程北边死张该交规万取拉格望觉术领共确传师观清今切院让识候带导争运笑飞风步改收根干造言联持组每济车亲极林服快办议往元英士证近失转夫令准布始怎呢存未远叫台单影具罗字爱击流备兵连调深商算质团红集百需价花党华城石级整乐三" +
            "哈啊哦嗯哎呀哇噢嘿喂哼啧咦呃嘛吧呢啦咯呗嘞哟哦耶嘻吼呜唉嘻哈哈哈哈哈草卧槽牛逼厉害绝了笑死前方高能泪目打卡来了经典名场面爷青回弹幕护体一键三连下次一定好家伙真香离谱太强了破防绷不住急了典中典尊重祝福起飞起立致敬泪崩感人可爱帅气美丽漂亮好看好听好笑无敌震撼燃起来了高燃剪辑神作神回神曲神仙颜值身材节奏大师音乐特效画质高清全景立体空间氛围拉满沉浸体验字幕翻译配音演技剧情结局反转伏笔彩蛋细节满分封神年度最佳" +
            "欢迎感谢支持关注点赞投币收藏转发分享评论区见各位观众老爷大家好今天我们一起来看一下这个视频内容非常精彩千万不要错过记得开启弹幕体验更佳第一排前排占座围观吃瓜路过打卡签到每日一遍防止抑郁循环播放根本停不下来耳机党福利建议戴耳机观看全程高能无尿点空降成功感谢指路精准空降坐标时间轴" +
            "动画番剧电影游戏音乐舞蹈知识科技数码汽车生活美食动物鬼畜时尚娱乐影视纪录片资讯体育国创直播专栏课堂" +
            "零一二三四五六七八九十百千万亿兆点分秒小时天周月年春夏秋冬东南西北前后左右上下内外高低大小长短宽窄厚薄轻重快慢早晚新旧好坏美丑真假善恶喜怒哀乐爱恨情仇生死离别聚散悲欢" +
            "红橙黄绿青蓝紫黑白灰粉棕金银铜铁锡铅水火木土风雷雨雪霜露雾云霞虹日月星辰天地宇宙银河黑洞量子物理化学数学编程代码算法模型智能语音视觉渲染引擎光追帧率延迟带宽像素清晰度蓝光杜比全景声立体声";

        [MenuItem("ABPlayer/Bake Danmaku Font Asset")]
        public static void BakeDanmakuFontAsset()
        {
            var sourceFont = AssetDatabase.LoadAssetAtPath<Font>(SourceFontPath);
            if (!sourceFont)
                throw new InvalidOperationException($"[DanmakuFontBaker] Source font not found at {SourceFontPath}");

            string priorityChars = BuildPriorityCharacterSet(out var seen);
            string extraChars = BuildSecondaryCharacterSet(seen);
            Debug.Log($"[DanmakuFontBaker] Baking priority={priorityChars.Length} + secondary={extraChars.Length} chars at {SamplingPointSize}pt pad {AtlasPadding} into {AtlasSize}x{AtlasSize} SDFAA...");

            var fontAsset = TMP_FontAsset.CreateFontAsset(
                sourceFont,
                SamplingPointSize,
                AtlasPadding,
                GlyphRenderMode.SDFAA,
                AtlasSize,
                AtlasSize,
                AtlasPopulationMode.Dynamic,
                false);

            if (!fontAsset)
                throw new InvalidOperationException("[DanmakuFontBaker] TMP_FontAsset.CreateFontAsset returned null");

            fontAsset.name = "DanmakuFont";
            fontAsset.isMultiAtlasTexturesEnabled = false;
            fontAsset.boldStyle = 0.45f;

            // Stage 1: Pack ASCII, punctuation, kana, and ultra-high-frequency Chinese/danmaku chars first.
            fontAsset.TryAddCharacters(priorityChars, out string priorityMissing);
            int missingCount = string.IsNullOrEmpty(priorityMissing) ? 0 : priorityMissing.Length;

            // Stage 2: Pack remaining GB2312 Level-1 Simplified Chinese chars in chunks until atlas is full.
            const int chunkSize = 256;
            for (int offset = 0; offset < extraChars.Length; offset += chunkSize)
            {
                int before = fontAsset.characterTable != null ? fontAsset.characterTable.Count : 0;
                int len = Math.Min(chunkSize, extraChars.Length - offset);
                string slice = extraChars.Substring(offset, len);
                fontAsset.TryAddCharacters(slice, out string sliceMissing);
                int after = fontAsset.characterTable != null ? fontAsset.characterTable.Count : 0;
                if (!string.IsNullOrEmpty(sliceMissing))
                    missingCount += sliceMissing.Length;
                if (after <= before)
                    break;
            }
            int bakedCount = fontAsset.characterTable != null ? fontAsset.characterTable.Count : 0;

            // Lock to Static mode with zero runtime source-font dependency.
            fontAsset.atlasPopulationMode = AtlasPopulationMode.Static;
            fontAsset.isMultiAtlasTexturesEnabled = false;
            fontAsset.ReadFontAssetDefinition();
            if (fontAsset.atlasTexture && fontAsset.atlasTexture.isReadable)
                fontAsset.atlasTexture.Apply(false, false);

            // Configure Mobile SDF material matching AssetVerifier invariants.
            Shader sdfShader = Shader.Find("TextMeshPro/Mobile/Distance Field");
            if (sdfShader && fontAsset.material)
                fontAsset.material.shader = sdfShader;
            if (fontAsset.material && fontAsset.atlasTexture)
            {
                fontAsset.material.name = "DanmakuFont Material";
                fontAsset.material.mainTexture = fontAsset.atlasTexture;
                fontAsset.material.SetFloat("_TextureWidth", fontAsset.atlasWidth);
                fontAsset.material.SetFloat("_TextureHeight", fontAsset.atlasHeight);
                fontAsset.material.SetFloat("_GradientScale", fontAsset.atlasPadding + 1f);
                fontAsset.material.SetFloat("_WeightBold", 0.45f);
                fontAsset.material.SetColor("_FaceColor", Color.white);
                fontAsset.material.SetFloat("_FaceDilate", 0.04f);
                // Serialize OUTLINE_ON into the baked asset material so Unity IL2CPP Release builds never strip the outline variant.
                fontAsset.material.EnableKeyword("OUTLINE_ON");
                fontAsset.material.SetColor("_OutlineColor", new Color(0f, 0f, 0f, 0.92f));
                fontAsset.material.SetFloat("_OutlineWidth", 0.20f);
                fontAsset.material.SetFloat("_OutlineSoftness", 0.04f);
                fontAsset.material.SetFloat("_CullMode", 0f);
                fontAsset.material.hideFlags = HideFlags.None;
            }
            if (fontAsset.atlasTexture)
            {
                fontAsset.atlasTexture.name = "DanmakuFont Atlas";
                fontAsset.atlasTexture.hideFlags = HideFlags.None;
            }

            if (AssetDatabase.LoadAssetAtPath<UnityEngine.Object>(OutputAssetPath) != null)
                AssetDatabase.MoveAssetToTrash(OutputAssetPath);

            AssetDatabase.CreateAsset(fontAsset, OutputAssetPath);
            if (fontAsset.atlasTexture)
                AssetDatabase.AddObjectToAsset(fontAsset.atlasTexture, fontAsset);
            if (fontAsset.material)
                AssetDatabase.AddObjectToAsset(fontAsset.material, fontAsset);

            var so = new SerializedObject(fontAsset);
            var srcProp = so.FindProperty("m_SourceFontFile");
            if (srcProp != null) srcProp.objectReferenceValue = null;
            var popProp = so.FindProperty("m_AtlasPopulationMode");
            if (popProp != null) popProp.intValue = 0;
            so.ApplyModifiedPropertiesWithoutUndo();

            EditorUtility.SetDirty(fontAsset);
            AssetDatabase.SaveAssets();
            AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);

            var reloaded = AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(OutputAssetPath);
            if (!reloaded || reloaded.atlasTextureCount != 1 || !reloaded.atlasTexture || !reloaded.material)
                throw new InvalidOperationException("[DanmakuFontBaker] Baked DanmakuFont.asset failed reload verification!");

            Debug.Log(
                $"[DanmakuFontBaker] SUCCESS: {OutputAssetPath} | glyphs={bakedCount} (missing={missingCount}) | " +
                $"atlas={reloaded.atlasWidth}x{reloaded.atlasHeight} (count={reloaded.atlasTextureCount}) | " +
                $"pt={reloaded.faceInfo.pointSize} pad={reloaded.atlasPadding} mode={reloaded.atlasPopulationMode}");

            if (bakedCount < MinExpectedGlyphs)
            {
                throw new InvalidOperationException(
                    $"[DanmakuFontBaker] Expected >= {MinExpectedGlyphs} baked glyphs, got {bakedCount}");
            }
        }

        static string BuildPriorityCharacterSet(out HashSet<char> seen)
        {
            var sb = new StringBuilder(1400);
            var set = new HashSet<char>();

            void AddChar(char c)
            {
                if (!char.IsControl(c) && set.Add(c))
                    sb.Append(c);
            }

            void AddString(string s)
            {
                if (string.IsNullOrEmpty(s)) return;
                for (int i = 0; i < s.Length; i++)
                    AddChar(s[i]);
            }

            // 1. Printable ASCII (0x20..0x7E)
            for (int c = 0x20; c <= 0x7E; c++)
                AddChar((char)c);

            // 2. Common CJK & Fullwidth punctuation, math/arrows/brackets, music notes, hearts, stars
            AddString(
                "\u3000\u3001\u3002\u300A\u300B\u300C\u300D\u300E\u300F\u3010\u3011\u3014\u3015" +
                "\uFF01\uFF02\uFF03\uFF04\uFF05\uFF06\uFF07\uFF08\uFF09\uFF0A\uFF0B\uFF0C\uFF0D\uFF0E\uFF0F" +
                "\uFF1A\uFF1B\uFF1C\uFF1D\uFF1E\uFF1F\uFF20\uFF3B\uFF3D\uFF3F\uFF5B\uFF5C\uFF5D\uFF5E" +
                "\u2014\u2018\u2019\u201C\u201D\u2026\u2022\u00B7\u00D7\u00F7\u00B0\u2190\u2191\u2192\u2193" +
                "\u2605\u2606\u2665\u266A\u266B\u2764\u25CB\u25CF\u25A1\u25A0\u25B3\u25B2\u221E\u2248\u2260\u2264\u2265");

            // 3. Basic Hiragana & Katakana (common in anime/JP video danmaku)
            for (int c = 0x3041; c <= 0x3096; c++) AddChar((char)c);
            for (int c = 0x30A1; c <= 0x30FC; c++) AddChar((char)c);

            // 4. Curated ultra-high-frequency Simplified Chinese & Bilibili danmaku characters
            AddString(PriorityChineseChars);

            seen = set;
            return sb.ToString();
        }

        static string BuildSecondaryCharacterSet(HashSet<char> seen)
        {
            var sb = new StringBuilder(3800);

            void AddChar(char c)
            {
                if (!char.IsControl(c) && seen.Add(c))
                    sb.Append(c);
            }

            // 5. GB2312 Level-1 Simplified Chinese (3,755 standard common characters, zones 0xB0..0xD7)
            int gbAdded = AppendGb2312Level1(AddChar);
            if (gbAdded < 2000)
            {
                // Fallback if GBK/GB2312 codepage is unavailable in runtime environment.
                for (int c = 0x4E00; c <= 0x9FFF && seen.Count < 4200; c++)
                    AddChar((char)c);
            }

            return sb.ToString();
        }

        static int AppendGb2312Level1(Action<char> addChar)
        {
            Encoding gb = null;
            try { gb = Encoding.GetEncoding(936); } catch { }
            if (gb == null)
            {
                try { gb = Encoding.GetEncoding("GB2312"); } catch { }
            }
            if (gb == null) return 0;

            int count = 0;
            byte[] pair = new byte[2];
            for (int hi = 0xB0; hi <= 0xD7; hi++)
            {
                int loMax = (hi == 0xD7) ? 0xF9 : 0xFE;
                for (int lo = 0xA1; lo <= loMax; lo++)
                {
                    pair[0] = (byte)hi;
                    pair[1] = (byte)lo;
                    string decoded = gb.GetString(pair);
                    if (decoded.Length == 1 && decoded[0] != '\uFFFD')
                    {
                        addChar(decoded[0]);
                        count++;
                    }
                }
            }
            return count;
        }
    }
}
