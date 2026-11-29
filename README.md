# CamCast

Android 前置摄像头采集 + 可定制参数 RTMP 推流 app。基于 [RootEncoder 2.8.2](https://github.com/pedroSG94/RootEncoder)（Camera2 + MediaCodec + RTMP）。

## 可定制参数

| 参数 | 说明 | 默认 |
|---|---|---|
| RTMP URL | 任意 RTMP 服务器地址 + stream key | `rtmp://192.168.1.50/live/cam` |
| 分辨率 | 宽 × 高 | 1280×720 |
| 帧率 | 1–60，受相机 HAL 限制 | 30 |
| 视频码率 | kbps | 2000 |
| 关键帧间隔 | 秒（MediaCodec i-frame-interval） | 1 |
| 旋转 | 0/90/180/270 | 0 |
| 编码 Profile | baseline / main / high | baseline |
| 音频 | 开关 + 采样率 + 码率 | 44100/128k |
| 断线重连 | 毫秒 | 2000 |

预设管理：按名称保存/加载多组参数；JSON 导出/导入到
`/sdcard/Android/data/io.github.goodbanner.camcast/files/camcast-presets.json`。

启动后默认切到**前置摄像头**（多摄设备），界面按钮可随时切换前后摄。

## 构建

GitHub Actions 默认生成**未签名 release APK**，不再上传 debug APK：

- `build`：JDK 17 + Gradle 9.7.1，构建 CamCast 和 CamProbe；附件为 `CamCast-release-unsigned`、`CamProbe-release-unsigned`。
- `camswap-build`：JDK 17 + Gradle 8.11.1，构建 CamSwap 的三个 ABI；附件为 `CamSwap-release-unsigned`，真机按 CPU 架构选择 APK（常见为 `arm64-v8a`）。
- push 自动触发，或 Actions 页手动 `Run workflow`；默认不勾选 `sign_release`。
- 每次构建都会检查包名、`DEBUGGABLE=false`、签名模式和 ZIP 完整性，并附上带 SHA-256 的 `release-verification.json`。

未签名 APK 需要先用你固定保管的密钥签名才能安装。后续版本使用同一密钥；更换证书不能直接普通覆盖旧的 debug 签名安装，先备份数据并安排迁移。

需要 CI 直接签名时，在仓库 Secrets 配置 `KEYSTORE_BASE64`、`KEYSTORE_PASSWORD`、`KEY_ALIAS`、`KEY_PASSWORD`，手动运行时勾选 `sign_release`。附件名以 `-signed` 结尾；缺少密钥或使用 Android Debug 证书会让构建失败，不会静默降级。

本地构建（无需 wrapper jar，使用对应版本的 Gradle）：

```bash
# CamCast + CamProbe：不设置 KEYSTORE_PATH 时输出 unsigned release
unset KEYSTORE_PATH
gradle :app:assembleRelease :probe:assembleRelease
# CamSwap 另在 camswap/ 项目运行；需按工作流准备 Dobby、NDK 和 CMake
# 若配置了 camswap/local.properties 的发行密钥，本地 CamSwap 会使用该密钥
(cd camswap && gradle :app:assembleRelease)
```

本地发行签名也可通过 `KEYSTORE_PATH`、`KEYSTORE_PASSWORD`、`KEY_ALIAS`、`KEY_PASSWORD` 指定；三个应用均不将 release 回退为 debug 签名。

## 验证输出格式

```bash
ffprobe rtmp://<你的服务器>/live/<key>
#   Stream #0: Video: h264 (Baseline), 1280x720, 30 fps, yuv420p
```

`ffprobe` 输出应与设置面板逐项一致；分辨率档位报 `prepareVideo 失败` 说明该组合设备编码器不支持，换相邻档位。

## CamProbe（LSPosed 相机参数探针）

`probe/` 模块：hook 目标 app 的相机调用，把"它要了什么参数"全部打到 `logcat -s CamProbe`。

抓取项：`openCamera` 的 cameraId、`ImageReader.newInstance` 的宽×高+格式（`0x22 PRIVATE`=GPU 消费，Java 层注不进）、`CaptureRequest` 的 AE 帧率区间+裁剪区、Camera1 的 `setPreviewSize/Format/FpsRange` 与 `setParameters(flatten)`、MediaRecorder 录像参数，全部附调用栈。

安装：LSPosed 启用 CamProbe → 作用域勾目标 app → 重启目标 app → `adb logcat -s CamProbe`。

### 探测数据 → CamCast 预设（App 内一键）

目标 app 走完相机流程 → 打开 **CamProbe**，看「探测数据」刷新 → 填推流地址 → 点**「导出到 CamCast」** → CamCast 自动收到并合并预设（Toast 提示数量）→ CamCast 里预设名填包名 → 「加载预设」。

链路：Hook(目标进程) --广播--> PresetReceiver 落盘 → ProbeActivity 导出 --广播--> CamCast.PresetReceiver 合并。保持 CamProbe 至少启动过一次（未启动过的 app 收不到广播）。

### 探测数据 → CamCast 预设（离线脚本，备用）

```bash
adb logcat -s CamCapture -d > probe.txt      # 实际 tag 是 CamProbe
adb logcat -s CamProbe -d > probe.txt
python3 tools/probe2preset.py probe.txt -o camcast-presets.json
adb push camcast-presets.json /sdcard/Android/data/io.github.goodbanner.camcast/files/camcast-presets.json
```

CamCast 里点「导入预设」→ 预设名填目标包名 → 「加载预设」→ 参数自动填入并应用。

映射：`ImageReader w×h → width/height`（优先）、`AE_FPS 上界 → fps`；码率/关键帧不走相机 API，探测不到，用默认值（2000k/1s），装完界面里手调。`--exact` 保持原始分辨率，`--url` 统一填推流地址。

## 权限

`CAMERA`、`RECORD_AUDIO`、`INTERNET`，运行时申请。
