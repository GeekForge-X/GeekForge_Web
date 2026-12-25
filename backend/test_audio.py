"""本地音频配置、推流契约和会话清理测试，禁止访问真实设备。"""
import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError
import media


class AudioTests(unittest.IsolatedAsyncioTestCase):
    """测试替身只响应当前会话，不启动板端媒体程序。"""

    def setUp(self):
        """替换配置路径和全局会话，独立测试各接口。"""
        config = media.read_config()
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        overrides = patch.multiple(
            media, CONFIG_PATH=Path(self.directory.name) / "media.ini",
            session=media.MediaSession(), talk=media.TalkSession(),
        )
        overrides.start()
        self.addCleanup(overrides.stop)
        media.save_config(config)
        router = media.media_routes({"device": "first"})
        self.routes = {(next(iter(route.methods)), route.path.split("/media/")[1]): route.endpoint
                       for route in router.routes}

    async def test_settings(self):
        """检查缺省配置、局部更新、重读和拒绝错误类型。"""
        read = self.routes["GET", "audio"]
        update = self.routes["PATCH", "audio"]
        self.assertEqual((await read("first"))["speaker_volume"], 50)
        for invalid in [{"speaker_volume": -1}, {"speaker_volume": 101}, {"speaker_volume": True},
                        {"noise_suppression": 1}, {"noise_suppression_level": "max"}, {"unknown": 1}]:
            with self.assertRaises(ValidationError):
                media.AudioSettings(**invalid)
        with self.assertRaises(HTTPException):
            await update(media.AudioSettings(), "first")
        with self.assertRaises(HTTPException):
            await update(media.AudioSettings(speaker_volume=20), "other")
        await update(media.AudioSettings(speaker_volume=0), "first")
        await update(media.AudioSettings(auto_gain_control=True), "first")
        self.assertEqual(media.audio_settings(media.read_config()).packet(), "0 1 1 1 1 1 100")
        for invalid_gain in (-1, 101, True, "50"):
            with self.assertRaises(ValidationError):
                media.AudioSettings(microphone_gain=invalid_gain)
        await update(media.AudioSettings(microphone_gain=35), "first")
        self.assertEqual(media.audio_settings(media.read_config()).packet(), "0 1 1 1 1 1 35")

    async def test_talk(self):
        """验证纯音频、随机流名、占用保护和所有者释放。"""
        start = self.routes["POST", "talk"]
        request = SimpleNamespace(scope={"server": ("10.1.1.1", 8000)})
        offer = media.PlaybackOffer(sdp="m=audio 9 RTP/AVP 111\na=sendonly\na=rtpmap:111 opus/48000/2")
        with self.assertRaises(HTTPException):
            await start(request, media.PlaybackOffer(sdp="m=video 9"), "first")
        with self.assertRaises(HTTPException):
            await start(request, offer, "other")
        with patch.object(media, "query_server", return_value={"code": 0, "sdp": "answer"}) as query, \
                patch.object(media, "close_push") as close:
            self.assertEqual(await start(request, offer, "first"), {"sdp": "answer"})
            self.assertEqual(query.call_args.args[-1], "push")
            self.assertTrue(media.talk.server["stream"].startswith("talk_"))
            with self.assertRaises(HTTPException):
                await start(request, offer, "first")
            await media.session.release("other")
            self.assertEqual(media.talk.owner, "first")
            await media.session.release("first")
            self.assertIsNone(media.talk.task)
            self.assertIsNone(media.talk.owner)
            close.assert_called_once()

    async def test_opus_receiver(self):
        """模拟查流及本地接收端反馈，确保运行中视频复用同一进程。"""
        talk = media.talk
        talk.server = {"stream": "talk_test", "app": "live", "rtsp_port": "554"}
        talk.owner = "first"
        media.session.process = SimpleNamespace(returncode=None)
        result = {"code": 0, "data": [{"stream": "talk_test", "schema": "rtsp", "tracks": [
            {"codec_type": 1, "codec_id_name": "opus", "ready": True}]}]}
        with patch.object(media, "query_server", return_value=result), patch.object(media, "close_push"), \
                patch.object(talk.link, "send") as send:
            talk.task = asyncio.create_task(talk.monitor())
            for _ in range(100):
                if send.called:
                    break
                await asyncio.sleep(0.02)
            send.assert_called_with("play rtsp://127.0.0.1:554/live/talk_test")
            talk.link.state = "playing"
            await asyncio.sleep(0.55)
            self.assertEqual(talk.state, "playing")
            await talk.stop()
            self.assertTrue(media.session.running())
