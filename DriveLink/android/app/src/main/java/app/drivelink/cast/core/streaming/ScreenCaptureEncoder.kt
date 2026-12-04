package app.drivelink.cast.core.streaming

import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.projection.MediaProjection
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Surface
import app.drivelink.cast.core.model.DisplayOrientation
import app.drivelink.cast.core.model.DisplayProfile
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * Hardware-accelerated low-latency screen encoder using MediaProjection -> Surface -> MediaCodec.
 * Registers MediaProjection.Callback (mandatory on Android 14+ / API 34+) and caches SPS/PPS
 * codec config so every IDR keyframe is self-contained.
 */
class ScreenCaptureEncoder(
    private val mediaProjection: MediaProjection,
    private val scope: CoroutineScope,
    private val onEncodedNalu: suspend (ByteArray, Int) -> Unit,
    private val onCodecFallback: (String) -> Unit = {},
    private val onProjectionStopped: () -> Unit = {}
) {
    private var codec: MediaCodec? = null
    private var inputSurface: Surface? = null
    private val displaySlot = ProjectionDisplaySlot<VirtualDisplay, Surface>(
        create = { width, height, density, surface ->
            mediaProjection.createVirtualDisplay(
                "BYD-Wireless-Display", width, height, density,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, surface, null, null
            )
        },
        resize = { display, width, height, density -> display.resize(width, height, density) },
        setSurface = { display, surface -> display.surface = surface },
        release = { display -> display.release() }
    )
    private var drainJob: Job? = null
    private var codecGuard: CodecOperationGuard? = null
    private var codecConfigNalu: ByteArray? = null
    private var callbackRegistered = false
    private var activeProfile: DisplayProfile? = null
    private var activeOrientation: DisplayOrientation = DisplayOrientation.LANDSCAPE
    private var activeDensityDpi: Int = 0
    private val frameGovernor = FrameRateGovernor(60)

    private val projectionCallback = object : MediaProjection.Callback() {
        override fun onStop() {
            stop()
            onProjectionStopped()
        }
    }

    fun start(profile: DisplayProfile, orientation: DisplayOrientation, densityDpi: Int) {
        stopEncoder(keepDisplay = true)
        if (!callbackRegistered) {
            mediaProjection.registerCallback(projectionCallback, Handler(Looper.getMainLooper()))
            callbackRegistered = true
        }

        val (width, height) = profile.dimensionsFor(orientation)
        val requestedMime = profile.codec.mimeType
        var selectedMime = requestedMime
        var activeCodec: MediaCodec? = null
        for (candidateMime in listOf(requestedMime, MediaFormat.MIMETYPE_VIDEO_AVC).distinct()) {
            val format = MediaFormat.createVideoFormat(candidateMime, width, height).apply {
                setInteger(
                    MediaFormat.KEY_COLOR_FORMAT,
                    MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface
                )
                setInteger(MediaFormat.KEY_BIT_RATE, profile.bitrateMbps * 1_000_000)
                setInteger(MediaFormat.KEY_FRAME_RATE, profile.targetFps)
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
                setInteger(MediaFormat.KEY_PRIORITY, 0)
                setLong(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 100_000L)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
                }
            }
            val created = runCatching {
                MediaCodec.createEncoderByType(candidateMime).apply {
                    // A candidate that refuses the format must be released here: otherwise a failed
                    // fallback attempt keeps a native encoder allocated for the rest of the session.
                    try {
                        configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                    } catch (error: Throwable) {
                        runCatching { release() }
                        throw error
                    }
                }
            }.getOrNull()
            if (created != null) {
                activeCodec = created
                selectedMime = candidateMime
                break
            }
        }
        val encoder = requireNotNull(activeCodec) {
            onProjectionStopped()
            "No hardware video encoder available"
        }
        val surface = try {
            encoder.createInputSurface()
        } catch (error: Throwable) {
            runCatching { encoder.release() }
            throw error
        }
        try {
            encoder.start()
        } catch (error: Throwable) {
            runCatching { surface.release() }
            runCatching { encoder.release() }
            throw error
        }
        // Announced only once the encoder is actually running, so a codec that fails to start
        // can never move the session profile away from the codec that is really in use.
        if (selectedMime != requestedMime) {
            onCodecFallback(selectedMime)
        }

        try {
            // Android 14+ permits only one virtual display per projection.
            // Keep the display and replace its surface on codec reconfiguration.
            displaySlot.attach(width, height, densityDpi, surface)
        } catch (error: Throwable) {
            runCatching { displaySlot.release() }
            runCatching { encoder.stop() }
            runCatching { encoder.release() }
            runCatching { surface.release() }
            throw error
        }

        codec = encoder
        inputSurface = surface
        activeProfile = profile
        activeOrientation = orientation
        activeDensityDpi = densityDpi
        frameGovernor.targetFps = profile.targetFps
        frameGovernor.reset()

        val guard = CodecOperationGuard()
        codecGuard = guard
        drainJob = scope.launch(Dispatchers.Default) {
            var codecConfigNalu: ByteArray? = null
            val bufferInfo = MediaCodec.BufferInfo()
            while (isActive) {
                // MediaCodec buffers are valid only while the codec is running.
                // Copy and release under the same guard as stop(), but never hold
                // the lock while suspending in the network callback.
                val output = runCatching {
                    guard.withCodec {
                        val index = encoder.dequeueOutputBuffer(bufferInfo, 10_000L)
                        if (index < 0) null else {
                            try {
                                val outBuffer = encoder.getOutputBuffer(index)
                                if (outBuffer == null || bufferInfo.size <= 0) null else {
                                    val bytes = ByteArray(bufferInfo.size)
                                    outBuffer.position(bufferInfo.offset)
                                    outBuffer.get(bytes)
                                    EncodedOutput(bytes, bufferInfo.flags, bufferInfo.presentationTimeUs.toInt())
                                }
                            } finally {
                                encoder.releaseOutputBuffer(index, false)
                            }
                        }
                    }
                }.getOrElse {
                    if (isActive) onProjectionStopped()
                    return@launch
                }
                if (!isActive) return@launch
                if (output != null) {
                    val nalu = output.bytes
                    val isConfig = (output.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0
                    val isKey = (output.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0
                    if (isConfig) {
                        codecConfigNalu = nalu
                        runCatching { onEncodedNalu(nalu, output.presentationTimeUs) }
                    } else if (isKey && codecConfigNalu != null) {
                        val combined = codecConfigNalu + nalu
                        if (frameGovernor.shouldEmit(System.nanoTime(), isKeyFrame = true)) {
                            runCatching { onEncodedNalu(combined, output.presentationTimeUs) }
                        }
                    } else if (frameGovernor.shouldEmit(System.nanoTime(), isKeyFrame = false)) {
                        runCatching { onEncodedNalu(nalu, output.presentationTimeUs) }
                    }
                }
            }
        }
    }

    private data class EncodedOutput(val bytes: ByteArray, val flags: Int, val presentationTimeUs: Int)

    fun reconfigure(profile: DisplayProfile, orientation: DisplayOrientation, densityDpi: Int) {
        start(profile, orientation, densityDpi)
    }

    /**
     * Applies bitrate/FPS changes to the running encoder. Returns true when the change was live;
     * false means the caller must restart (dimensions or codec changed), which is deliberately not
     * done from inside a codec callback to avoid recursive restarts.
     */
    fun applyProfile(profile: DisplayProfile, orientation: DisplayOrientation, densityDpi: Int): Boolean {
        val current = activeProfile ?: return false
        val plan = EncoderReconfiguration.plan(current, profile)
        if (plan.requiresRestart) {
            start(profile, orientation, densityDpi)
            return false
        }
        if (!plan.canApplyLive) return true
        val params = Bundle().apply {
            putInt(MediaCodec.PARAMETER_KEY_VIDEO_BITRATE, profile.bitrateMbps * 1_000_000)
            putInt(MediaFormat.KEY_FRAME_RATE, profile.targetFps)
        }
        val applied = runCatching { codecGuard?.withCodec { codec?.setParameters(params); true } }.getOrNull()
        if (applied != true) return false
        frameGovernor.targetFps = profile.targetFps
        activeProfile = profile
        activeOrientation = orientation
        activeDensityDpi = densityDpi
        requestKeyFrame()
        return true
    }

    fun updateBitrateMbps(bitrateMbps: Int) {
        val profile = activeProfile ?: return
        applyProfile(
            profile.copy(bitrateMbps = bitrateMbps),
            activeOrientation,
            activeDensityDpi
        )
    }

    fun requestKeyFrame() {
        val params = Bundle().apply {
            putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0)
        }
        runCatching { codecGuard?.withCodec { codec?.setParameters(params) } }
    }

    fun stop() = stopEncoder(keepDisplay = false)

    private fun stopEncoder(keepDisplay: Boolean) {
        drainJob?.cancel()
        drainJob = null
        if (keepDisplay) {
            displaySlot.detach()
        } else {
            runCatching { displaySlot.release() }
        }
        codecGuard?.close {
            runCatching { codec?.stop() }
            runCatching { codec?.release() }
            codec = null
        }
        codecGuard = null
        runCatching { inputSurface?.release() }
        inputSurface = null
    }

    fun releaseProjection() {
        stop()
        if (callbackRegistered) {
            runCatching { mediaProjection.unregisterCallback(projectionCallback) }
            callbackRegistered = false
        }
    }
}
