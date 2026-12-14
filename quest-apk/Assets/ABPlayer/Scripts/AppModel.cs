using UnityEngine;
using ABPlayer.Models;

namespace ABPlayer
{
    public class AppModel : MonoBehaviour
    {
        public ReactiveProperty<Feed> CurrentFeed { get; } = new(null);
        public void SetCurrentFeed(Feed feed) => CurrentFeed.Value = feed;
    }
}
