package com.softwaare.trackingnumber.scan

import androidx.annotation.OptIn
import androidx.camera.core.ExperimentalGetImage
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions

/**
 * CameraX analyzer that reads the text of a delivery note or invoice (ML Kit, offline) and reports
 * the order number found on it, or null. [onNumber] is called on the main thread.
 */
class DocumentTextAnalyzer(private val onNumber: (String?) -> Unit) : ImageAnalysis.Analyzer {

    private val recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)

    @OptIn(ExperimentalGetImage::class)
    override fun analyze(image: ImageProxy) {
        val mediaImage = image.image
        if (mediaImage == null) {
            image.close()
            return
        }
        val input = InputImage.fromMediaImage(mediaImage, image.imageInfo.rotationDegrees)
        recognizer.process(input)
            .addOnSuccessListener { text ->
                val lines = text.textBlocks.flatMap { block ->
                    block.lines.mapNotNull { line ->
                        line.boundingBox?.let { TextLine(line.text, it.left, it.top, it.right, it.bottom) }
                    }
                }
                onNumber(OrderNumberReader.find(lines))
            }
            .addOnCompleteListener { image.close() }
    }

    fun close() = recognizer.close()
}
