package com.bettergi.pocket.pathing.executor

import com.bettergi.pocket.pathing.input.CameraControl
import com.bettergi.pocket.pathing.input.GameInput
import com.bettergi.pocket.pathing.input.InputResult
import com.bettergi.pocket.pathing.minimap.CameraOrientation
import com.bettergi.pocket.pathing.minimap.MiniMapLocator
import com.bettergi.pocket.pathing.model.HandledException
import org.opencv.core.Mat
import kotlin.math.abs

/**
 * 把视角转到目标角度。计算与 BGI `CameraRotateTask` 相同，输出改成视角区滑动。
 */
class CameraRotateTask(
    private val runtime: PathingRuntime,
    private val input: GameInput,
    private val locator: MiniMapLocator,
    private val log: (String) -> Unit,
) {
    /** 根据连续转向实测响应自动放大步进倍率，适配高分辨率/低灵敏度机型，避免慢转导致走弧线。 */
    private var adaptiveGainScale = 1.0
    private var lastTargetOrientation: Int? = null
    private var lastDiff: Float? = null

    /** @return 滑动前的差角。差角为 0 时不滑动。 */
    fun rotateToApproach(targetOrientation: Int, miniMap: Mat): Float {
        val diff = CameraControl.angleDiff(CameraOrientation.computeMiniMap(miniMap), targetOrientation.toFloat())
        updateAdaptiveGain(targetOrientation, diff)
        if (diff == 0f) return 0f
        dispatchRotation(diff)
        return diff
    }

    fun waitUntilRotatedTo(targetOrientation: Int, maxDiff: Int, maxTryTimes: Int = 160): Boolean {
        var count = 0
        try {
            while (!runtime.cancelled) {
                val frame = runtime.nextFrame(LocationReport.FRESH_FRAME_TIMEOUT_MS) ?: return false
                try {
                    val miniMap = locator.extract(frame.bgr) ?: return false
                    try {
                        val diff = CameraControl.angleDiff(
                            CameraOrientation.computeMiniMap(miniMap),
                            targetOrientation.toFloat(),
                        )
                        updateAdaptiveGain(targetOrientation, diff)
                        if (abs(diff) < maxDiff) return true
                        dispatchRotation(diff)
                    } finally {
                        miniMap.release()
                    }
                } finally {
                    frame.bgr.release()
                }
                if (count >= maxTryTimes) {
                    log("视角转动到目标角度超时，停止转动")
                    return false
                }
                // PC 鼠标位移即时完成；触屏滑动有持续时间，先等笔画和游戏响应，再读下一帧。
                // 手机默认最多约 24 秒，允许慢设备完成连续触控和小角度微调。
                runtime.delay(CameraControl.SWIPE_MS + 50)
                count++
            }
            return false
        } finally {
            input.releaseView()
        }
    }

    private fun dispatchRotation(diff: Float) {
        val result = input.rotateByDiff(diff, adaptiveGainScale)
        if (result is InputResult.NotCalibrated) {
            throw HandledException("${result.what}未标定，无法转动视角")
        }
        if (!result.succeeded) throw HandledException("视角手势派发失败，停止当前任务")
    }

    private fun updateAdaptiveGain(targetOrientation: Int, diff: Float) {
        val prevDiff = lastDiff
        if (lastTargetOrientation == targetOrientation && prevDiff != null && prevDiff != 0f) {
            val sameSign = (prevDiff > 0f && diff > 0f) || (prevDiff < 0f && diff < 0f)
            if (!sameSign && abs(diff) > 3f) {
                adaptiveGainScale = (adaptiveGainScale * 0.5).coerceAtLeast(1.0)
            } else if (sameSign && abs(prevDiff) >= 8f && abs(diff) > abs(prevDiff) * 0.75f) {
                adaptiveGainScale = (adaptiveGainScale * 1.5).coerceAtMost(MAX_ADAPTIVE_GAIN)
            }
        }
        lastTargetOrientation = targetOrientation
        lastDiff = diff
    }

    private companion object {
        const val MAX_ADAPTIVE_GAIN = 6.0
    }
}
