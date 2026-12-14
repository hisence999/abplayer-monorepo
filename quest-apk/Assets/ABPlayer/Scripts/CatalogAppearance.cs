using UnityEngine;
using TMPro;

namespace ABPlayer
{
    [CreateAssetMenu(menuName = "ABPlayer/Catalog appearance")]
    public sealed class CatalogAppearance : ScriptableObject
    {
        [Header("Original ABPlayer controls")]
        public CatalogCard cardTemplate;
        public GameObject tagTemplate, searchTemplate, railTemplate;
        public Sprite panelSprite, labelSprite, circleSprite, pillSprite, contextSprite;
        public Sprite dropdownChevron;
        public Sprite Pill => pillSprite ? pillSprite : circleSprite;
        public TMP_FontAsset textFont;
        [Header("Layout in canvas pixels")]
        public Vector2 panel = new(1920, 1080);
        [Range(60,160)] public float railWidth = 68;
        [Range(220,540)] public float railHeight = 240;
        [Range(1,5)] public int columns = 3;
        [Range(12,100)] public int inset = 69;
        [Range(0,100)] public float gridInset = 47.5f;
        [Range(0,80)] public int cellInset = 20;
        [Range(8,76)] public float gutter = 37.5f;
        [Range(4,64)] public float rowGap = 22.5f;
        [Range(85,130)] public float onlineHeader = 108.8f;
        [Range(140,280)] public float localHeader = 160;
        public Vector2 tabSize = new(99,42), searchSize = new(570,63);
        public float tabGap = 25, toolbarCenterY = 54.4f;
        [Range(16,20)] public float toolbarGap = 18;
        [Range(.2f,1.2f)] public float openPlaybackSeconds = .62f, returnToCatalogSeconds = .40f;
        [Header("Playback bar in original ABPlayer control units")]
        public Sprite playbackLockSprite;
        [Range(82,106)] public float playerBarHeight = 90;
        [Range(20,34)] public float playerStatusHeight = 24;
        [Range(76,115)] public float playerTimelineInset = 102;
        [Range(72,152)] public float depthButtonWidth = 88;
        [Range(50,108)] public float toneButtonWidth = 58;
        [Range(42,108)] public float favoriteButtonWidth = 42;
        [Range(4,16)] public float playerActionGap = 8;
        [Range(18,26)] public float playerTitleSize = 20;
        [Range(14,20)] public float playerCaptionSize = 15;
        [Range(1.3f,2.4f)] public float coverAspect = 16f/9f;
        [Range(48,150)] public float captionHeight = 72.375f;
        [Range(.08f,.12f)] public float drawerDepthMetres = .1f;
        public Vector2 drawerSize = new(1560, 760);
        [Header("Type and colour")]
        public float headingSize = 30, titleSize = 21, labelSize = 21, smallSize = 18;
        public Color surface = new(.20f,.20f,.20f,.98f);
        public Color ink = Color.white, muted = new(.86f,.86f,.86f);
        public Color accent = new(.92f,.92f,.92f);
        public Color queuedFrame = new(.51f,.55f,.63f), preparingFrame = new(.18f,.48f,1);
        public Color readyFrame = new(.055f,.855f,.61f), failedFrame = new(.74f,.23f,.10f);
        [Header("Interaction and V2 optics")]
        [Range(.3f,1.3f)] public float holdSeconds = .60f;
        [Range(.05f,.6f)] public float tooltipSeconds = .15f;
        [Range(3,40)] public float dragThreshold = 12;
        [Range(.1f,1)] public float orbitSpeed = .303f;
        [Range(1,12)] public float stroke = 4.5f;
        [Range(4,32)] public float halo = 16;
        [Range(.1f,1)] public float completeFade = .32f;
        public float depthInSeconds = .95f, depthOutSeconds = .70f;
        public Shader frameShader, desktopDepthShader;
        static CatalogAppearance _active;
        internal static CatalogAppearance Active => _active ? _active : (_active = Resources.Load<CatalogAppearance>("CatalogAppearance"));
    }
}
