using ABPlayer;
using Xunit;

public class BilibiliSearchSuggestRegressions
{
    [Fact]
    public void PinyinAndInitialsTriggerAfterSubmitWhileCjkAndDirectInputsDoNot()
    {
        Assert.True(BilibiliSearchSuggestRules.ShouldFetchAfterSubmit("heishenhua", false, ""));
        Assert.True(BilibiliSearchSuggestRules.ShouldFetchAfterSubmit("zjl", false, null));
        Assert.True(BilibiliSearchSuggestRules.ShouldFetchAfterSubmit("  wudao  ", false, ""));

        // Direct video links / BV / ep inputs never trigger suggestions.
        Assert.False(BilibiliSearchSuggestRules.ShouldFetchLive("BV1xx411c7mD", true));
        Assert.False(BilibiliSearchSuggestRules.ShouldFetchAfterSubmit("BV1xx411c7mD", true, ""));

        // Already-Chinese queries still support live autocomplete, but do not re-open after submit.
        Assert.True(BilibiliSearchSuggestRules.ShouldFetchLive("黑神话", false));
        Assert.False(BilibiliSearchSuggestRules.ShouldFetchAfterSubmit("黑神话", false, ""));

        // Pure digits, whitespace, or overlong pastes do not trigger suggest.
        Assert.False(BilibiliSearchSuggestRules.ShouldFetchLive("123456", false));
        Assert.False(BilibiliSearchSuggestRules.ShouldFetchLive("   ", false));
        Assert.False(BilibiliSearchSuggestRules.ShouldFetchLive(new string('a', 60), false));

        // Dismissed or clicked term is suppressed case-insensitively.
        Assert.False(BilibiliSearchSuggestRules.ShouldFetchAfterSubmit("Heishenhua", false, "heishenhua"));
    }

    [Fact]
    public void NormalizeSuggestionsCleansHtmlDeduplicatesAndPromotesChineseForPinyin()
    {
        var raw = new[]
        {
            "heishenhua",
            "heishenhua gameplay",
            "<em class=\"suggest_high_light\">黑神话</em>悟空",
            "黑神话&amp;悟空",
            "黑神话悟空",
            "  黑神话\n钟馗  ",
            "   ",
            "黑神话"
        };

        var normalized = BilibiliSearchSuggestRules.NormalizeSuggestions(raw, "heishenhua", maxCount: 4);
        Assert.Equal(new[] { "黑神话悟空", "黑神话&悟空", "黑神话 钟馗", "黑神话" }, normalized);
    }

    [Fact]
    public void NormalizeSuggestionsPreservesOrderForCjkQueryAndRespectsMaxCount()
    {
        var raw = new[] { "黑神话", "黑神话悟空", "黑神话悟空reaction", "黑神话钟馗" };
        var normalized = BilibiliSearchSuggestRules.NormalizeSuggestions(raw, "黑神话", maxCount: 2);
        Assert.Equal(new[] { "黑神话悟空", "黑神话悟空reaction" }, normalized);
    }
}
