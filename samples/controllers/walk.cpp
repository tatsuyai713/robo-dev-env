#include <microduck/controller.hpp>

microduck::Action microduck::control(const Observation&, const Action& prediction) {
    return prediction;
}
