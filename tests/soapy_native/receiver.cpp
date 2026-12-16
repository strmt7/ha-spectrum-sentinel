// CI-only SoapySDR driver. The RX buffers contain generated I/Q, not radio data.
#include <SoapySDR/Constants.h>
#include <SoapySDR/Device.hpp>
#include <SoapySDR/Errors.h>
#include <SoapySDR/Formats.h>
#include <SoapySDR/Registry.hpp>
#include <SoapySDR/Version.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace {
constexpr char driver[] = "spectrum_sentinel_ci";
constexpr std::size_t fftSize = 128;
constexpr std::size_t total = 2 * fftSize;
constexpr std::size_t mtu = 61;
constexpr std::size_t chunk = 47;
constexpr double rateHz = 128000;
constexpr double centerHz = 100000000;
constexpr double tau = 6.2831853071795864769;
constexpr double intFullScale = 16384;

enum class Mode { none, cf32, cs16, earlyEnd };
enum class StreamState { closed, inactive, active };

void trace(const char *event)
{
    std::fprintf(stderr, "spectrum-native:%s\n", event);
}

Mode select(const SoapySDR::Kwargs &args)
{
    const auto key = args.find("driver");
    const auto mode = args.find("fixture_mode");
    if (args.size() != 2 || key == args.end() || key->second != driver || mode == args.end())
        return Mode::none;
    if (mode->second == "cf32") return Mode::cf32;
    if (mode->second == "cs16") return Mode::cs16;
    if (mode->second == "early_end") return Mode::earlyEnd;
    return Mode::none;
}

SoapySDR::KwargsList find(const SoapySDR::Kwargs &args)
{
    return select(args) == Mode::none ? SoapySDR::KwargsList{} : SoapySDR::KwargsList{args};
}

class Fixture final : public SoapySDR::Device {
public:
    explicit Fixture(Mode mode) : mode_(mode) {}

    std::string getDriverKey() const override { return driver; }
    std::size_t getNumChannels(int direction) const override
    {
        return direction == SOAPY_SDR_RX ? 1 : 0;
    }

    std::vector<std::string> getStreamFormats(int direction, std::size_t channel) const override
    {
        requireRx(direction, channel);
        return {format()};
    }

    std::string getNativeStreamFormat(int direction, std::size_t channel, double &scale) const override
    {
        requireRx(direction, channel);
        scale = mode_ == Mode::cs16 ? intFullScale : 1.0;
        return format();
    }

    void setSampleRate(int direction, std::size_t channel, double rate) override
    {
        requireRx(direction, channel);
        if (rate != rateHz) throw std::invalid_argument("Unexpected fixture rate");
        rate_ = rate;
    }

    double getSampleRate(int direction, std::size_t channel) const override
    {
        requireRx(direction, channel);
        return rate_;
    }

    void setFrequency(int direction, std::size_t channel, double hz, const SoapySDR::Kwargs &) override
    {
        requireRx(direction, channel);
        if (hz != centerHz) throw std::invalid_argument("Unexpected fixture frequency");
        center_ = hz;
    }

    double getFrequency(int direction, std::size_t channel) const override
    {
        requireRx(direction, channel);
        return center_;
    }

    void setGain(int direction, std::size_t channel, double gain) override
    {
        requireRx(direction, channel);
        if (gain != 10) throw std::invalid_argument("Unexpected fixture gain");
        gainSet_ = true;
    }

    SoapySDR::Stream *setupStream(int direction, const std::string &encoding,
                                  const std::vector<std::size_t> &channels, const SoapySDR::Kwargs &args) override
    {
        if (direction != SOAPY_SDR_RX || channels != std::vector<std::size_t>{0} || encoding != format() ||
            !args.empty() || state_ != StreamState::closed || rate_ != rateHz || center_ != centerHz || !gainSet_)
            throw std::invalid_argument("Unexpected fixture stream setup");
        state_ = StreamState::inactive;
        std::fprintf(stderr, "spectrum-native:setup %s\n", format());
        // SoapySDR treats this pointer as an opaque handle; it is never dereferenced.
        return reinterpret_cast<SoapySDR::Stream *>(&state_);
    }

    std::size_t getStreamMTU(SoapySDR::Stream *stream) const override
    {
        if (static_cast<const void *>(stream) != &state_ || state_ == StreamState::closed)
            throw std::logic_error("Fixture stream is not open");
        return mtu;
    }

    int activateStream(SoapySDR::Stream *stream, int flags, long long, std::size_t count) override
    {
        requireState(stream, StreamState::inactive);
        if (flags || count) return SOAPY_SDR_NOT_SUPPORTED;
        state_ = StreamState::active;
        cursor_ = 0;
        trace("activate");
        return 0;
    }

    int readStream(SoapySDR::Stream *stream, void *const *buffers, std::size_t requested,
                   int &flags, long long &timeNs, long timeoutUs) override
    {
        flags = 0;
        timeNs = 0;
        if (static_cast<const void *>(stream) != &state_ || state_ == StreamState::closed ||
            !buffers || !buffers[0] || requested == 0 || requested > mtu || timeoutUs < 0) {
            trace("read invalid");
            return SOAPY_SDR_STREAM_ERROR;
        }
        if (state_ == StreamState::inactive) {
            trace("read inactive");
            std::this_thread::sleep_for(std::chrono::microseconds(timeoutUs));
            return SOAPY_SDR_TIMEOUT;
        }
        if (cursor_ >= total || (mode_ == Mode::earlyEnd && cursor_ != 0)) {
            trace("read after end");
            return SOAPY_SDR_STREAM_ERROR;
        }

        const auto count = std::min({chunk, requested, total - cursor_});
        flags = SOAPY_SDR_HAS_TIME;
        if (mode_ == Mode::earlyEnd) flags |= SOAPY_SDR_END_BURST;
        timeNs = std::llround(cursor_ * (1e9 / rate_));
        const int toneBin = mode_ == Mode::cs16 ? -19 : 13;
        for (std::size_t i = 0; i < count; ++i) {
            const double phase = tau * toneBin * static_cast<double>((cursor_ + i) % fftSize) / fftSize;
            const bool firstWindow = cursor_ + i < fftSize;
            const bool louder = mode_ == Mode::cs16 ? firstWindow : !firstWindow;
            const double amplitude = louder ? 0.5 : 0.25;
            const double inPhase = amplitude * std::cos(phase);
            const double quadrature = amplitude * std::sin(phase);
            if (mode_ == Mode::cs16) {
                auto *iq = static_cast<std::int16_t *>(buffers[0]);
                iq[2 * i] = static_cast<std::int16_t>(std::lround(inPhase * intFullScale));
                iq[2 * i + 1] = static_cast<std::int16_t>(std::lround(quadrature * intFullScale));
            } else {
                auto *iq = static_cast<float *>(buffers[0]);
                iq[2 * i] = static_cast<float>(inPhase);
                iq[2 * i + 1] = static_cast<float>(quadrature);
            }
        }
        cursor_ += count;
        std::fprintf(stderr, "spectrum-native:read %zu %zu\n", requested, count);
        return static_cast<int>(count);
    }

    int deactivateStream(SoapySDR::Stream *stream, int flags, long long) override
    {
        requireState(stream, StreamState::active);
        if (flags) return SOAPY_SDR_NOT_SUPPORTED;
        state_ = StreamState::inactive;
        trace("deactivate");
        return 0;
    }

    void closeStream(SoapySDR::Stream *stream) override
    {
        requireState(stream, StreamState::inactive);
        state_ = StreamState::closed;
        trace("close");
    }

private:
    const char *format() const { return mode_ == Mode::cs16 ? SOAPY_SDR_CS16 : SOAPY_SDR_CF32; }

    static void requireRx(int direction, std::size_t channel)
    {
        if (direction != SOAPY_SDR_RX || channel != 0)
            throw std::invalid_argument("Fixture supports only RX channel zero");
    }

    void requireState(SoapySDR::Stream *stream, StreamState state) const
    {
        if (static_cast<const void *>(stream) != &state_ || state != state_)
            throw std::logic_error("Unexpected fixture stream state");
    }

    const Mode mode_;
    double rate_ = 0;
    double center_ = 0;
    bool gainSet_ = false;
    StreamState state_ = StreamState::closed;
    std::size_t cursor_ = 0;
};

SoapySDR::Device *make(const SoapySDR::Kwargs &args)
{
    const auto mode = select(args);
    if (mode == Mode::none) throw std::invalid_argument("Fixture needs an explicit test mode");
    return new Fixture(mode);
}

struct Registration {
    SoapySDR::Registry entry{driver, &find, &make, SOAPY_SDR_ABI_VERSION};
    Registration() { trace("load"); }
};
const Registration registration;
} // namespace