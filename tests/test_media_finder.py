"""Unit tests for direct audio/media URL extraction from lesson HTML."""

from getdump.extractors.media_finder import MediaItem, extract_embed_urls, extract_media_urls


def test_extract_audio_src_and_source_tags():
    html = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-content">
    <audio src="https://cdn.example.com/audio/intro.mp3" title="Вступление"></audio>
    <audio controls data-title="1F/48/CL/voice">
      <source src="/pl/files/voice_stream?id=48" type="audio/mpeg">
    </audio>
    <video controls>
      <source src="https://cdn.example.com/video/clip.mp4" type="video/mp4">
    </video>
  </div>
</body>
</html>
"""
    items = extract_media_urls(html)
    assert items == [
        MediaItem(kind="audio", url="https://cdn.example.com/audio/intro.mp3", title="Вступление"),
        MediaItem(kind="audio", url="/pl/files/voice_stream?id=48", title="1F/48/CL/voice"),
    ]


def test_extract_data_attributes_and_href_m4a_in_dom_order():
    html = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-content">
    <div class="player" data-src="/media/first.mp3?token=abc" data-title="Первый трек"></div>
    <a href="https://cdn.example.com/tracks/second.m4a">Второй трек</a>
    <div data-audio-track="/media/third.ogg" alt="Третий трек"></div>
    <audio src="/media/fourth.wav"></audio>
  </div>
</body>
</html>
"""
    items = extract_media_urls(html)
    assert items == [
        MediaItem(kind="audio", url="/media/first.mp3?token=abc", title="Первый трек"),
        MediaItem(kind="audio", url="https://cdn.example.com/tracks/second.m4a", title="Второй трек"),
        MediaItem(kind="audio", url="/media/third.ogg", title="Третий трек"),
        MediaItem(kind="audio", url="/media/fourth.wav", title="fourth.wav"),
    ]


def test_deduplicates_urls_preserving_first_occurrence_and_dom_order():
    html = """<!DOCTYPE html>
<html>
<body>
  <audio src="/audio/track1.mp3" title="Первое название"></audio>
  <div data-src="/audio/track2.m4a" data-name="Второй"></div>
  <a href="/audio/track1.mp3">Повторная ссылка</a>
  <audio><source src="/audio/track2.m4a" title="Повторный source"></audio>
</body>
</html>
"""
    items = extract_media_urls(html)
    assert items == [
        MediaItem(kind="audio", url="/audio/track1.mp3", title="Первое название"),
        MediaItem(kind="audio", url="/audio/track2.m4a", title="Второй"),
    ]


def test_ignores_junk_and_lesson_links():
    html = """<!DOCTYPE html>
<html>
<body>
  <a href="javascript:play('track.mp3')">JS link</a>
  <a href="#section-audio.mp3">Anchor link</a>
  <a href="mailto:user@example.com">Mail link</a>
  <a href="/teach/control/lesson/view?id=99">Другой урок</a>
  <div data-url="javascript:void(0)" data-file="#anchor"></div>
  <audio src=""></audio>
  <a href="https://cdn.example.com/valid/lesson_audio.mp3"></a>
</body>
</html>
"""
    items = extract_media_urls(html)
    assert items == [
        MediaItem(
            kind="audio",
            url="https://cdn.example.com/valid/lesson_audio.mp3",
            title="lesson_audio.mp3",
        )
    ]


def test_extract_media_urls_empty_html():
    assert extract_media_urls("") == []
    assert extract_media_urls("   \n\t ") == []


def test_extract_data_config_json_js_and_hidden_tabs():
    html = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-content">
    <div class="custom-player" data-config='{"url":"https://cdn.example.com/audio/voice.mp3"}' data-title="Голосовая практика"></div>
    <div class="tab-pane" style="display:none">
      <div data-config='{"url":"/pl/files/hidden_tab.m4a"}'></div>
      <script>
        window.audioPlayer = { file: "https:\\/\\/cdn.example.com\\/tracks\\/escaped.ogg?v=2" };
      </script>
    </div>
  </div>
</body>
</html>
"""
    items = extract_media_urls(html)
    assert items == [
        MediaItem(
            kind="audio",
            url="https://cdn.example.com/audio/voice.mp3",
            title="Голосовая практика",
        ),
        MediaItem(
            kind="audio",
            url="/pl/files/hidden_tab.m4a",
            title="hidden_tab.m4a",
        ),
        MediaItem(
            kind="audio",
            url="https://cdn.example.com/tracks/escaped.ogg?v=2",
            title="escaped.ogg",
        ),
    ]


def test_deduplicates_across_attributes_js_and_nav_without_dropping_nav():
    html = """<!DOCTYPE html>
<html>
<body>
  <nav>
    <a href="https://cdn.example.com/audio/nav_audio.mp3">Навигационное аудио</a>
  </nav>
  <div class="player"
       data-src="https://cdn.example.com/audio/voice.mp3"
       data-url="https://cdn.example.com/audio/voice.mp3"
       data-config='{"url":"https://cdn.example.com/audio/voice.mp3"}'
       data-title="Практика"></div>
  <script>
    var backupUrl = "https://cdn.example.com/audio/voice.mp3";
    var navBackup = "https://cdn.example.com/audio/nav_audio.mp3";
  </script>
</body>
</html>
"""
    items = extract_media_urls(html)
    assert items == [
        MediaItem(
            kind="audio",
            url="https://cdn.example.com/audio/nav_audio.mp3",
            title="Навигационное аудио",
        ),
        MediaItem(
            kind="audio",
            url="https://cdn.example.com/audio/voice.mp3",
            title="Практика",
        ),
    ]


def test_extract_embed_urls_filters_known_players_and_ignores_foreign_iframes():
    html = """<!DOCTYPE html>
<html>
<body>
  <iframe src="https://youtube.com/embed/abc123"></iframe>
  <iframe src="https://ads.example.com/widget"></iframe>
  <iframe src="https://PLAYER02.getcourse.ru/embed/101?autoplay=0"></iframe>
  <iframe src="https://player.kinescope.io/embed/xyz789"></iframe>
  <iframe src="https://cf-api-2.vhcdn.com/player/42"></iframe>
  <iframe src="https://kinescope.pro/e/999"></iframe>
  <iframe src="https://player.kinescope.io/embed/xyz789"></iframe>
  <iframe src="javascript:void(0)"></iframe>
  <iframe src=""></iframe>
</body>
</html>
"""
    assert extract_embed_urls(html) == [
        "https://PLAYER02.getcourse.ru/embed/101?autoplay=0",
        "https://player.kinescope.io/embed/xyz789",
        "https://cf-api-2.vhcdn.com/player/42",
        "https://kinescope.pro/e/999",
    ]
    assert extract_embed_urls("") == []
    assert extract_embed_urls("<div>No iframes</div>") == []
