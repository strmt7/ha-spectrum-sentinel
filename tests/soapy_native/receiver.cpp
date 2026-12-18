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
#include <limits>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <type_traits>
#include <vector>

namespace {
constexpr char driver[] = "spectrum_sentinel_ci";
constexpr std::size_t fftSize = 128;
constexpr std::size_t total = 2 * fftSize;
constexpr std::size_t mtu = 61;
constexpr std::size_t chunk = 47;
constexpr double rateHz = 128000;
constexpr double continuousRateHz = 65536;
constexpr std::size_t continuousMtu = 2053;
constexpr std::size_t continuousChunk = 1537;
constexpr std::size_t continuousSamples = 32768;
// Let the collector accumulate a full batch of 128 FFTs in each doomed window.
constexpr std::size_t overflowAt = 128 * fftSize + 113;
constexpr std::size_t clockJumpAt = overflowAt + 128 * fftSize + 79;
constexpr std::size_t recoverAt = clockJumpAt + 59;
constexpr double centerHz = 100000000;
constexpr double tau = 6.2831853071795864769;

enum class Encoding { cf32, cf64, cs8, cs16, cs32, cu8, cu16, cu32, packed };
enum class Scenario { burst, earlyEnd, recovery, failedStart, failedStop, failedClose };
enum class StreamState { closed, inactive, active };

struct Profile {
    std::string_view name;
    const char *format;
    Encoding encoding;
    double fullScale;
    int toneBin;
    bool louderFirst = false;
    Scenario scenario = Scenario::burst;
};

constexpr Profile profiles[] = {
    {"cf32", SOAPY_SDR_CF32, Encoding::cf32, 1.0, 13},
    {"cs16", SOAPY_SDR_CS16, Encoding::cs16, 16384.0, -19, true},
    {"cu8", SOAPY_SDR_CU8, Encoding::cu8, 128.0, 15},
    {"cu16", SOAPY_SDR_CU16, Encoding::cu16, 32768.0, -22},
    {"cu32", SOAPY_SDR_CU32, Encoding::cu32, 2147483648.0, 31},
    {"cu8_reverse", SOAPY_SDR_CU8, Encoding::cu8, 128.0, -15},
    {"cu16_reverse", SOAPY_SDR_CU16, Encoding::cu16, 32768.0, 22},
    {"cu32_reverse", SOAPY_SDR_CU32, Encoding::cu32, 2147483648.0, -31},
    {"cf64", SOAPY_SDR_CF64, Encoding::cf64, 2.0, -27},
    {"cs8", SOAPY_SDR_CS8, Encoding::cs8, 64.0, -16},
    {"cs32", SOAPY_SDR_CS32, Encoding::cs32, 1073741824.0, 21},
    {"cf32_reverse", SOAPY_SDR_CF32, Encoding::cf32, 1.0, -13},
    {"cs16_reverse", SOAPY_SDR_CS16, Encoding::cs16, 16384.0, 19, true},
    {"cf64_reverse", SOAPY_SDR_CF64, Encoding::cf64, 2.0, 27},
    {"cs8_reverse", SOAPY_SDR_CS8, Encoding::cs8, 64.0, 16},
    {"cs32_reverse", SOAPY_SDR_CS32, Encoding::cs32, 1073741824.0, -21},
    {"bad_formats", SOAPY_SDR_CF32, Encoding::cf32, 1.0, 13},
    {"bad_gain", SOAPY_SDR_CS16, Encoding::cs16, 16384.0, -19},
    {"failed_start", SOAPY_SDR_CF32, Encoding::cf32, 1.0, 13, false, Scenario::failedStart},
    {"failed_close", SOAPY_SDR_CF32, Encoding::cf32, 1.0, 13, false, Scenario::failedClose},
    {"failed_stop", SOAPY_SDR_CF32, Encoding::cf32, 1.0, 13, false, Scenario::failedStop},
    {"packed_only", SOAPY_SDR_CS12, Encoding::packed, 2048.0, 0},
    {"early_end", SOAPY_SDR_CF32, Encoding::cf32, 1.0, 13, false, Scenario::earlyEnd},
    {"continuous_recovery", SOAPY_SDR_CF32, Encoding::cf32, 1.0, 13, false, Scenario::recovery},
};

void trace(const char *event)
{
    std::fprintf(stderr, "spectrum-native:%s\n", event);
}

const Profile *select(const SoapySDR::Kwargs &args)
{
    const auto key = args.find("driver");
    const auto mode = args.find("fixture_mode");
    if (args.size() != 2 || key == args.end() || key->second != driver || mode == args.end())
        return nullptr;
    for (const auto &profile : profiles) {
        if (profile.name == std::string_view(mode->second)) return &profile;
    }
    return nullptr;
}

SoapySDR::KwargsList find(const SoapySDR::Kwargs &args)
{
    return select(args) ? SoapySDR::KwargsList{args} : SoapySDR::KwargsList{};
}

template<typename Scalar>
void storeIq(void *buffer, std::size_t index, double real, double imag)
{
    auto *iq = static_cast<Scalar *>(buffer);
    if constexpr (std::is_integral_v<Scalar>) {
        iq[2 * index] = static_cast<Scalar>(std::llround(real));
        iq[2 * index + 1] = static_cast<Scalar>(std::llround(imag));
    } else {
        iq[2 * index] = static_cast<Scalar>(real);
        iq[2 * index + 1] = static_cast<Scalar>(imag);
    }
}

class Fixture final : public SoapySDR::Device {
public:
    explicit Fixture(const Profile &profile) : profile_(profile) {}

    std::string getDriverKey() const override { return driver; }
    std::size_t getNumChannels(int direction) const override
    {
        return direction == SOAPY_SDR_RX ? 1 : 0;
    }

    std::vector<std::string> getStreamFormats(int direction, std::size_t channel) const override
    {
        requireRx(direction, channel);
        if (profile_.name == "bad_formats") return {profile_.format, ""};
        return {profile_.format};
    }

    std::string getNativeStreamFormat(int direction, std::size_t channel, double &scale) const override
    {
        requireRx(direction, channel);
        scale = profile_.fullScale;
        return profile_.format;
    }

    void setSampleRate(int direction, std::size_t channel, double rate) override
    {
        requireRx(direction, channel);
        if (rate != expectedRate()) throw std::invalid_argument("Unexpected fixture rate");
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

    std::vector<std::string> listGains(int direction, std::size_t channel) const override
    {
        requireRx(direction, channel);
        if (!gainSet_ || state_ != StreamState::closed)
            throw std::logic_error("Gain query outside configuration");
        if (profile_.encoding != Encoding::cs16) return {};
        return {"VGA", "LNA"};
    }

    double getGain(int direction, std::size_t channel, const std::string &name) const override
    {
        requireRx(direction, channel);
        if (!gainSet_ || state_ != StreamState::closed || profile_.encoding != Encoding::cs16)
            throw std::logic_error("Unadvertised gain read");
        // Both profiles sum to 10 dB but allocate gain differently.
        const bool reversed = profile_.toneBin > 0;
        if (name == "LNA") return reversed ? 2.0 : 8.0;
        if (name == "VGA") {
            if (profile_.name == "bad_gain") return std::numeric_limits<double>::quiet_NaN();
            return reversed ? 8.0 : 2.0;
        }
        throw std::invalid_argument("Unknown gain stage");
    }

    SoapySDR::Stream *setupStream(int direction, const std::string &encoding,
                                  const std::vector<std::size_t> &channels, const SoapySDR::Kwargs &args) override
    {
        if (direction != SOAPY_SDR_RX || channels != std::vector<std::size_t>{0} || encoding != profile_.format ||
            !args.empty() || state_ != StreamState::closed || rate_ != expectedRate() ||
            center_ != centerHz || !gainSet_ || profile_.encoding == Encoding::packed)
            throw std::invalid_argument("Unexpected fixture stream setup");
        state_ = StreamState::inactive;
        std::fprintf(stderr, "spectrum-native:setup %s\n", profile_.format);
        // SoapySDR treats this pointer as an opaque handle; it is never dereferenced.
        return reinterpret_cast<SoapySDR::Stream *>(&state_);
    }

    std::size_t getStreamMTU(SoapySDR::Stream *stream) const override
    {
        if (static_cast<const void *>(stream) != &state_ || state_ == StreamState::closed)
            throw std::logic_error("Fixture stream is not open");
        return expectedMtu();
    }

    int activateStream(SoapySDR::Stream *stream, int flags, long long, std::size_t count) override
    {
        requireState(stream, StreamState::inactive);
        if (flags || count) return SOAPY_SDR_NOT_SUPPORTED;
        if (profile_.scenario == Scenario::failedStart) {
            trace("start rejected");
            return SOAPY_SDR_STREAM_ERROR;
        }
        state_ = StreamState::active;
        cursor_ = 0;
        overflowSent_ = false;
        clockOffset_ = 0;
        trace("activate");
        return 0;
    }

    int readStream(SoapySDR::Stream *stream, void *const *buffers, std::size_t requested,
                   int &flags, long long &timeNs, long timeoutUs) override
    {
        flags = 0;
        timeNs = 0;
        if (static_cast<const void *>(stream) != &state_ || state_ == StreamState::closed ||
            !buffers || !buffers[0] || requested == 0 || requested > expectedMtu() || timeoutUs < 0) {
            trace("read invalid");
            return SOAPY_SDR_STREAM_ERROR;
        }
        if (state_ == StreamState::inactive) {
            trace("read inactive");
            std::this_thread::sleep_for(std::chrono::microseconds(timeoutUs));
            return SOAPY_SDR_TIMEOUT;
        }
        const auto limit = recovering() ? recoverAt + continuousSamples : total;
        if (cursor_ >= limit || (profile_.scenario == Scenario::earlyEnd && cursor_ != 0)) {
            trace("read after end");
            return SOAPY_SDR_STREAM_ERROR;
        }

        if (recovering() && cursor_ == overflowAt && !overflowSent_) {
            trace("overflow");
            overflowSent_ = true;
            clockOffset_ += 16;
            return SOAPY_SDR_OVERFLOW;
        }
        if (recovering() && cursor_ == clockJumpAt) {
            trace("clock discontinuity");
            clockOffset_ += 64;
        }

        const auto boundary = recovering() ? nextBoundary(limit) : limit;
        const auto count = std::min({recovering() ? continuousChunk : chunk, requested, boundary - cursor_});
        flags = SOAPY_SDR_HAS_TIME;
        if (profile_.scenario == Scenario::earlyEnd) flags |= SOAPY_SDR_END_BURST;
        timeNs = std::llround((cursor_ + clockOffset_) * (1e9 / rate_));
        const bool discarded = recovering() && cursor_ < recoverAt;
        const int toneBin = discarded ? -19 : profile_.toneBin;
        for (std::size_t i = 0; i < count; ++i) {
            const double phase = tau * toneBin * static_cast<double>((cursor_ + i) % fftSize) / fftSize;
            const bool firstWindow = cursor_ + i < fftSize;
            const bool louder = profile_.louderFirst ? firstWindow : !firstWindow;
            const double amplitude = discarded ? 0.9 : (recovering() || louder ? 0.5 : 0.25);
            const double real = amplitude * profile_.fullScale * std::cos(phase);
            const double imag = amplitude * profile_.fullScale * std::sin(phase);
            switch (profile_.encoding) {
            case Encoding::cf32: storeIq<float>(buffers[0], i, real, imag); break;
            case Encoding::cf64: storeIq<double>(buffers[0], i, real, imag); break;
            case Encoding::cs8: storeIq<std::int8_t>(buffers[0], i, real, imag); break;
            case Encoding::cs16: storeIq<std::int16_t>(buffers[0], i, real, imag); break;
            case Encoding::cs32: storeIq<std::int32_t>(buffers[0], i, real, imag); break;
            case Encoding::cu8: storeIq<std::uint8_t>(buffers[0], i, real + 128.0, imag + 128.0); break;
            case Encoding::cu16: storeIq<std::uint16_t>(buffers[0], i, real + 32768.0, imag + 32768.0); break;
            case Encoding::cu32: storeIq<std::uint32_t>(buffers[0], i, real + 2147483648.0, imag + 2147483648.0); break;
            case Encoding::packed: return SOAPY_SDR_NOT_SUPPORTED;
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
        return profile_.scenario == Scenario::failedStop ? SOAPY_SDR_STREAM_ERROR : 0;
    }

    void closeStream(SoapySDR::Stream *stream) override
    {
        requireState(stream, StreamState::inactive);
        state_ = StreamState::closed;
        trace("close");
        if (profile_.scenario == Scenario::failedClose)
            throw std::runtime_error("Fixture close failed");
    }

private:
    bool recovering() const { return profile_.scenario == Scenario::recovery; }
    double expectedRate() const { return recovering() ? continuousRateHz : rateHz; }
    std::size_t expectedMtu() const { return recovering() ? continuousMtu : mtu; }

    std::size_t nextBoundary(std::size_t limit) const
    {
        for (auto boundary : {overflowAt, clockJumpAt, recoverAt}) {
            if (cursor_ < boundary) return boundary;
        }
        return limit;
    }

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

    const Profile &profile_;
    double rate_ = 0;
    double center_ = 0;
    bool gainSet_ = false;
    StreamState state_ = StreamState::closed;
    std::size_t cursor_ = 0;
    bool overflowSent_ = false;
    std::size_t clockOffset_ = 0;
};

SoapySDR::Device *make(const SoapySDR::Kwargs &args)
{
    const auto *profile = select(args);
    if (!profile) throw std::invalid_argument("Fixture needs an explicit test mode");
    return new Fixture(*profile);
}

struct Registration {
    SoapySDR::Registry entry{driver, &find, &make, SOAPY_SDR_ABI_VERSION};
    Registration() { trace("load"); }
};
const Registration registration;
} // namespace