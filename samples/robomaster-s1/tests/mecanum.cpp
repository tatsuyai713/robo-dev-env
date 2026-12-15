#include <s1/mecanum.hpp>
#include <limits>

namespace {
void require(bool ok) {
    if (!ok) throw std::runtime_error("mecanum contract");
}
template<class Op> void rejected(Op op) {
    try { op(); } catch (const std::invalid_argument&) { return; }
    throw std::runtime_error("accepted invalid command");
}
}
int main() {
    using namespace std::chrono_literals;
    const s1::Mecanum m;
    require(m.inverse(0.1, 0, 0) == s1::WheelRates{2, 2, 2, 2});
    require(m.inverse(0, 0.1, 0) == s1::WheelRates{-2, 2, 2, -2});
    require(m.inverse(0, 0, 1) == s1::WheelRates{-4, 4, -4, 4});
    require(m.direct({1, -2, 3, -4}) == s1::WheelRates{1, -2, 3, -4});
    const auto body = m.forward(m.inverse(.1, -.2, .3));
    require(std::abs(body[0] - .1) < 1e-10 && std::abs(body[1] + .2) < 1e-10 &&
            std::abs(body[2] - .3) < 1e-10);
    const s1::Mecanum custom(.125, .125, .375, 10);
    require(custom.inverse(2, 0, 1) == s1::WheelRates{6, 10, 6, 10});
    rejected([]{ s1::Mecanum invalid(0); });
    rejected([&]{ m.direct({21, 0, 0, 0}); });
    rejected([&]{ m.inverse(0, std::numeric_limits<double>::infinity(), 0); });
    rejected([&]{ m.forward({0, NAN, 0, 0}); });
    s1::WheelSample raw;
    for (auto& tick : raw.encoder_ticks) require(!tick);
    require(!raw.mono_ns);
    s1::WheelPreview p;
    const auto t = s1::WheelPreview::Clock::now();
    auto has = [](const auto& text, const char* key){ return text.find(key) != std::string::npos; };
    struct Fixture : s1::EncoderReader {
        s1::WheelSample sample{{0, -73, std::nullopt, 12345678901LL}, 9001};
        s1::WheelSample read() override { return sample; }
    } reader;
    s1::WheelPreview measured(m, &reader);
    auto sample = measured.command("WHEELS 1 2 3 4", t);
    require(has(sample, "[0,-73,null,12345678901]") && has(sample, "\"encoder_mono_ns\":9001"));
    require(has(sample, "\"applied\":false"));
    reader.sample.mono_ns.reset();
    require(has(measured.json(t), "[null,null,null,null]"));
    require(has(p.command("DRIVE 0.1 0 0", t), "[2,2,2,2]"));
    require(has(p.json(t + 249ms), "\"mode\":\"drive\""));
    require(has(p.json(t + 250ms), "\"stale\":true"));
    require(has(p.json(t + 251ms), "[0,0,0,0]"));
    require(has(p.command("WHEELS 1 -2 3 -4"), "[1,-2,3,-4]"));
    require(has(p.command("STOP"), "\"stale\":false"));
    for (auto line : {"DRIVE", "DRIVE 1 2 3 4", "DRIVE nan 0 0", "DRIVE 1-2 0",
                      "WHEELS 0 0 0 -21", "WHEELS 0 0 0 1x"}) {
        auto response = p.command(line);
        require(has(response, "\"error\":\"") && has(response, "\"applied\":false"));
        require(has(response, "[0,0,0,0]") && has(response, "[null,null,null,null]"));
    }
}
