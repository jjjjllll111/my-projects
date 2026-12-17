"""Patch macVNC for WAN performance.

- Skip ScreenCaptureKit idle frames.
- Mark only ScreenCaptureKit dirty rectangles.
- Copy pixel rows honoring the source stride (fixes artifacts).
Run: python3 patch-macvnc.py /path/to/macVNC/src/mac.m
"""
import pathlib
import sys


def norm(value):
    return value.replace("\r\n", "\n")


path = pathlib.Path(sys.argv[1])
source = norm(path.read_text())
original = source

old_null = """          CVPixelBufferRef pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer);
          if(!pixelBuffer)
              return;
"""
new_null = old_null + """
          /* Skip idle frames and publish only the changed rectangles. */
          CFArrayRef attachments = CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, false);
          if (!attachments || CFArrayGetCount(attachments) < 1)
              return;
          NSDictionary *frameInfo = (__bridge NSDictionary *)CFArrayGetValueAtIndex(attachments, 0);
          NSNumber *frameStatus = frameInfo[SCStreamFrameInfoStatus];
          if (frameStatus && frameStatus.integerValue != SCFrameStatusComplete)
              return;
          NSArray *dirtyRects = frameInfo[SCStreamFrameInfoDirtyRects];
"""

old_memcpy = """          memcpy(backBuffer,
                 CVPixelBufferGetBaseAddress(pixelBuffer),
                 CGDisplayPixelsWide(displayID) *  CGDisplayPixelsHigh(displayID) * 4);
"""
new_memcpy = """          {
              size_t srcStride = CVPixelBufferGetBytesPerRow(pixelBuffer);
              size_t width = CVPixelBufferGetWidth(pixelBuffer);
              size_t height = CVPixelBufferGetHeight(pixelBuffer);
              size_t dstStride = CGDisplayPixelsWide(displayID) * 4;
              uint8_t *src = (uint8_t *)CVPixelBufferGetBaseAddress(pixelBuffer);
              uint8_t *dst = (uint8_t *)backBuffer;
              for (size_t row = 0; row < height; row++) {
                  memcpy(dst + row * dstStride, src + row * srcStride, width * 4);
              }
          }
"""

old_mark = """          /*
            Mark modified rect in new framebuffer.
            ScreenCaptureKit does not have something like CGDisplayStreamUpdateGetRects(),
            so mark the whole framebuffer.
           */
          rfbMarkRectAsModified(rfbScreen, 0, 0, CGDisplayPixelsWide(displayID), CGDisplayPixelsHigh(displayID));
"""
new_mark = """          /*
            Mark only the rectangles ScreenCaptureKit reported as dirty.
           */
          if (dirtyRects && dirtyRects.count > 0) {
              for (NSDictionary *value in dirtyRects) {
                  CGRect rect = CGRectNull;
                  if (CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)value, &rect) && !CGRectIsNull(rect)) {
                      rfbMarkRectAsModified(rfbScreen, rect.origin.x, rect.origin.y,
                                            rect.origin.x + rect.size.width, rect.origin.y + rect.size.height);
                  }
              }
          } else {
              rfbMarkRectAsModified(rfbScreen, 0, 0, CGDisplayPixelsWide(displayID), CGDisplayPixelsHigh(displayID));
          }
"""

for old, new, label in (
    (old_null, new_null, "pixelBuffer block"),
    (old_memcpy, new_memcpy, "memcpy block"),
    (old_mark, new_mark, "mark block"),
):
    if old not in source:
        raise SystemExit(f"patch failed: {label} not found")
    source = source.replace(old, norm(new), 1)

if source == original:
    raise SystemExit("patch made no changes")

path.write_text(source)
print("macVNC dirty-rect patch applied")
