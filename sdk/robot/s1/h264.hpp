#pragma once
#include <wels/codec_api.h>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <vector>

namespace s1 {
// One instance per stream. Encode 1280x720 NV12 to 640x360 H.264 Baseline.
// Input is borrowed for one call. The returned Annex B access unit owns its bytes.
class H264Encoder {
public:
    static constexpr unsigned width = 640, height = 360, fps = 15;
    static constexpr unsigned source_width = width * 2, source_height = height * 2;

    // Caller-owned NV12 plane. The HAL may align Y and UV differently.
    struct Plane {
        const std::uint8_t* data;
        std::size_t bytes;
        unsigned stride;
    };

private:
    static constexpr unsigned pixels = width * height;
    struct Release {
        void operator()(ISVCEncoder* encoder) const noexcept {
            encoder->Uninitialize();
            WelsDestroySVCEncoder(encoder);
        }
    };
    std::unique_ptr<ISVCEncoder, Release> api;
    std::vector<std::uint8_t> i420;

    static void validate_plane(Plane plane, unsigned rows) {
        if (!plane.data || plane.stride < source_width || plane.stride > 8192 ||
            (plane.stride & 1) ||
            plane.bytes < std::size_t(plane.stride) * (rows - 1) + source_width)
            throw std::invalid_argument("invalid NV12 plane or truncated row");
    }

    static void downsample(Plane luma, Plane chroma, SSourcePicture& dst) {
        for (unsigned y = 0; y < height; ++y) {
            const auto* row = luma.data + 2 * y * luma.stride;
            auto* out = dst.pData[0] + y * width;
            for (unsigned x = 0; x < width; ++x) out[x] = row[2 * x];
        }
        // Skip padded columns and take one UV pair from each 2x2 chroma block.
        for (unsigned y = 0; y < height / 2; ++y) {
            const auto* row = chroma.data + 2 * y * chroma.stride;
            auto* u = dst.pData[1] + y * (width / 2);
            auto* v = dst.pData[2] + y * (width / 2);
            for (unsigned x = 0; x < width / 2; ++x) {
                u[x] = row[4 * x];
                v[x] = row[4 * x + 1];
            }
        }
    }

public:
    H264Encoder(const H264Encoder&) = delete;
    H264Encoder& operator=(const H264Encoder&) = delete;
    H264Encoder() : i420(pixels * 3 / 2) {
        ISVCEncoder* encoder = nullptr;
        if (WelsCreateSVCEncoder(&encoder) != cmResultSuccess || !encoder)
            throw std::runtime_error("OpenH264 encoder creation failed");
        api.reset(encoder);
        int quiet = WELS_LOG_QUIET;
        SEncParamExt p{};
        if (api->SetOption(ENCODER_OPTION_TRACE_LEVEL, &quiet) != cmResultSuccess ||
            api->GetDefaultParams(&p) != cmResultSuccess)
            throw std::runtime_error("OpenH264 configuration failed");
        p.iUsageType = CAMERA_VIDEO_REAL_TIME;
        p.iPicWidth = width;
        p.iPicHeight = height;
        p.fMaxFrameRate = fps;
        p.iSpatialLayerNum = p.iTemporalLayerNum = 1;
        p.iMultipleThreadIdc = 1;
        p.iComplexityMode = LOW_COMPLEXITY;
        p.iEntropyCodingModeFlag = 0;
        p.uiIntraPeriod = fps;
        p.eSpsPpsIdStrategy = CONSTANT_ID;
        p.iRCMode = RC_BITRATE_MODE;
        p.iTargetBitrate = 800000;
        p.bEnableFrameSkip = false;
        p.bEnableSceneChangeDetect = false;
        auto& layer = p.sSpatialLayers[0];
        layer.iVideoWidth = width;
        layer.iVideoHeight = height;
        layer.fFrameRate = fps;
        layer.iSpatialBitrate = p.iTargetBitrate;
        layer.uiProfileIdc = PRO_BASELINE;
        layer.sSliceArgument.uiSliceMode = SM_SINGLE_SLICE;
        if (api->InitializeExt(&p) != cmResultSuccess)
            throw std::runtime_error("OpenH264 initialization failed");
    }

    // Contiguous Y and UV planes with identical stride. Use a stream-relative
    // timestamp in milliseconds. No files, devices or pacing are involved.
    std::vector<std::uint8_t> encode(const std::uint8_t* data, std::size_t bytes,
                                     unsigned stride, std::int64_t milliseconds) {
        if (!data || stride < source_width || stride > 8192 || (stride & 1) ||
            bytes < std::size_t(stride) * (source_height + source_height / 2))
            throw std::invalid_argument("expected complete NV12 1280x720 with even stride 1280..8192");
        const std::size_t offset = std::size_t(stride) * source_height;
        return encode_planes({data, offset, stride}, {data + offset, bytes - offset, stride},
                             milliseconds);
    }

    // Explicit views from a verified HAL layout. Never infer UV offset or
    // stride from allocation size. Both buffers are borrowed for this call.
    std::vector<std::uint8_t> encode_planes(Plane luma, Plane chroma, std::int64_t milliseconds) {
        validate_plane(luma, source_height);
        validate_plane(chroma, source_height / 2);
        if (milliseconds < 0) throw std::invalid_argument("negative timestamp");
        SSourcePicture picture{};
        picture.iColorFormat = videoFormatI420;
        picture.iPicWidth = width;
        picture.iPicHeight = height;
        picture.iStride[0] = width;
        picture.iStride[1] = picture.iStride[2] = width / 2;
        picture.pData[0] = i420.data();
        picture.pData[1] = i420.data() + pixels;
        picture.pData[2] = i420.data() + pixels + pixels / 4;
        downsample(luma, chroma, picture);
        picture.uiTimeStamp = milliseconds;
        SFrameBSInfo frame{};
        if (api->EncodeFrame(&picture, &frame) != cmResultSuccess ||
            frame.eFrameType == videoFrameTypeSkip || frame.iFrameSizeInBytes <= 0 ||
            frame.iLayerNum < 1 || frame.iLayerNum > MAX_LAYER_NUM_OF_FRAME)
            throw std::runtime_error("OpenH264 produced no usable frame");

        // Copy the non-VCL layer (SPS/PPS) as well as the video slices before
        // the next EncodeFrame replaces the encoder-owned output buffers.
        int remaining = frame.iFrameSizeInBytes;
        std::vector<std::uint8_t> output;
        output.reserve(remaining);
        for (int i = 0; i < frame.iLayerNum; ++i) {
            const auto& layer = frame.sLayerInfo[i];
            if (!layer.pNalLengthInByte || !layer.pBsBuf || layer.iNalCount < 1 ||
                layer.iNalCount > MAX_NAL_UNITS_IN_LAYER)
                throw std::runtime_error("invalid OpenH264 layer");
            int length = 0;
            for (int j = 0; j < layer.iNalCount; ++j) {
                const int n = layer.pNalLengthInByte[j];
                if (n <= 0 || n > remaining) throw std::runtime_error("invalid NAL size");
                remaining -= n;
                length += n;
            }
            output.insert(output.end(), layer.pBsBuf, layer.pBsBuf + length);
        }
        if (remaining) throw std::runtime_error("incomplete H.264 frame");
        return output;
    }
};
} // namespace s1
