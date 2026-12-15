#include <microduck/body.hpp>
#include <microduck/client.hpp>

namespace microduck {
class SocketBody final : public Body {
    Client client;
public:
    SocketBody() { client.subscribe(50); }
    Json read() override { return client.state(); }
    void move(double x, double y, double yaw) override { client.move(x, y, yaw); }
};
std::unique_ptr<Body> open_body() { return std::make_unique<SocketBody>(); }
}
