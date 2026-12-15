#include "policy.hpp"
#ifdef ROBOT_USER_POLICY
#include "control.hpp"
#endif
#include <mutex>
#include <fstream>
#include <zenoh-pico.h>

#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <unistd.h>

#ifdef S1_NEON_KERNEL
namespace s1_policy { Vec infer_neon(Vec); }
#endif

namespace {

using namespace s1_policy;
using Clock=std::chrono::steady_clock;
using Backend = Vec (*)(Vec);
#ifdef S1_NEON_KERNEL
bool has_neon() {
    // Android's legacy NDK target may predate the getauxval libc wrapper.
    std::ifstream aux("/proc/self/auxv",std::ios::binary);
    uint32_t pair[2];
    while (aux.read(reinterpret_cast<char*>(pair),sizeof pair)) {
        constexpr uint32_t hwcap=16, neon=1u<<12; // Linux ARM32 AT_HWCAP and HWCAP_NEON
        if (pair[0]==hwcap) return (pair[1]&neon)!=0;
    }
    return false;
}

using Samples = std::array<Vec,128>;
double benchmark(Backend fn, const Samples& inputs) {
    // Measure single-observation calls through the same function pointer as runtime.
    float sum=0;
    constexpr int repeats=16;
    auto start=Clock::now();
    for (int i=0;i<repeats;i++) for (auto a: inputs) {
        auto v=fn(a);
        sum+=v[0]+v[1];
    }
    auto elapsed=Clock::now()-start;
    if (!std::isfinite(sum)) throw std::runtime_error("invalid benchmark result");
    return std::chrono::duration<double,std::nano>(elapsed).count()/(inputs.size()*repeats);
}

Backend select_backend() {
    if (!has_neon()) {
        std::cout<<"ARM NEON unavailable"<<std::endl;
        return infer;
    }
    Samples inputs{};
    float error=0;
    for (unsigned i=0;i<inputs.size();i++) {
        // Cover a stop, short distances and full-scale headings in all quadrants.
        float r=i==0 ? 0.f : .06f+.05f*(i%7);
        auto a=inputs[i]=observe(0,0,2.39996323f*i,r,0);
        auto v=infer_neon(a), ref=infer(a);
        for (int j=0;j<2;j++) {
            if (!std::isfinite(v[j]) || !std::isfinite(ref[j]) || std::abs(v[j])>speed ||
                (i==0 && v[j]!=0)) {
                std::cerr<<"NEON output check failed"<<std::endl;
                return infer;
            }
            error=std::max(error,std::abs(v[j]-ref[j]));
        }
    }
    std::cout<<"NEON parity samples="<<inputs.size()<<" max_abs_m_s="<<error<<std::endl;
    if (error>1e-5f) return infer;
    std::array<double,7> scalar{}, neon{};
    for (unsigned i=0;i<scalar.size();i++) {
        if (i%2) neon[i]=benchmark(infer_neon,inputs);
        scalar[i]=benchmark(infer,inputs);
        if (!(i%2)) neon[i]=benchmark(infer_neon,inputs);
    }
    std::sort(scalar.begin(),scalar.end());
    std::sort(neon.begin(),neon.end());
    std::cout<<"median_ns_per_inference scalar="<<scalar[3]<<" neon="<<neon[3]<<std::endl;
    return neon[3]>0 && neon[3]<scalar[3] ? infer_neon : infer;
}
#else
Backend select_backend() { return infer; }
#endif

constexpr char odom[]="/nav_msgs::msg::dds_::Odometry_/RIHS01_3cc97dc7fb7502f8714462c526d369e35b603cfc34d946e3f2eda2766dfec6e0";
constexpr char goal[]="/geometry_msgs::msg::dds_::Point_/RIHS01_6963084842a9b04494d6b2941d11444708d892da2f4b09843b9c43f42a7f6881";
constexpr char twist[]="/geometry_msgs::msg::dds_::Twist_/RIHS01_9c45bf16fe0983d80e3cfe750d6835843d265a9a6c46bd2e609fcddde6fb8d2a";
constexpr char qos[]="/::,10:,:,:,,";
struct State {
    std::mutex lock;
    float x{},y{},yaw{},gx{},gy{};
    bool target=false;
    Clock::time_point last{};
    unsigned frames=0;
};
void check(z_result_t rc, const char* operation) {
    if (rc < 0) throw std::runtime_error(operation);
}

// Drop handles in reverse declaration order, including on a timeout.
template<class T> struct Owned {
    T value{};
    Owned() = default;
    Owned(const Owned&) = delete;
    Owned& operator=(const Owned&) = delete;
    ~Owned() { z_drop(z_move(value)); }
};


template<bool pose>
void receive(z_loaned_sample_t* sample, void* context) {
    Owned<z_owned_slice_t> slice;
    if(z_bytes_to_slice(z_sample_payload(sample),&slice.value)<0) return;
    auto p=z_slice_data(z_loan(slice.value));
    auto n=z_slice_len(z_loan(slice.value));
    if(n<4 || p[0]!=0 || p[1]!=1) return;
    p+=4; n-=4;
    size_t offset=0;
    if(pose) {
        offset=8;
        for(int i=0;i<2;i++) {
            offset=(offset+3)&~size_t(3);
            if(offset+4>n) return;
            uint32_t len;
            std::memcpy(&len,p+offset,4);
            offset+=4;
            if(!len || len>n-offset || p[offset+len-1]) return;
            offset+=len;
        }
        offset=(offset+7)&~size_t(7);
    }
    double values[pose?7:3];
    if(offset+sizeof values>n) return;
    std::memcpy(values,p+offset,sizeof values);
    for(double v:values) if(!std::isfinite(v)||std::abs(v)>1e6) return;
    auto& state=*static_cast<State*>(context);
    std::lock_guard<std::mutex> guard(state.lock);
    if(pose) {
        double x=values[3],y=values[4],z=values[5],w=values[6];
        if(std::abs(x*x+y*y+z*z+w*w-1)>.01) return;
        state.x=values[0]; state.y=values[1];
        state.yaw=std::atan2(2*(w*z+x*y),1-2*(y*y+z*z));
        state.last=Clock::now();
        ++state.frames;
    } else {
        state.gx=values[0]; state.gy=values[1]; state.target=true;
    }
}
void announce(const z_loaned_session_t* session, z_owned_liveliness_token_t* token,
              const std::string& path) {
    z_view_keyexpr_t key;
    check(z_view_keyexpr_from_str(&key, path.c_str()), "graph key");
    check(z_liveliness_declare_token(session, token, z_loan(key), nullptr), "graph declaration");
}

void publish(const z_loaned_publisher_t* pub, const z_id_t& zid, uint64_t seq, Vec velocity) {
    uint8_t cdr[52]={0,1,0,0};
    double body[6]={velocity[0],velocity[1]};
    std::memcpy(cdr+4,body,sizeof body);
    // rmw_zenoh attachment: sequence, source timestamp (ns), length-prefixed GID.
    using namespace std::chrono;
    uint64_t ns = duration_cast<nanoseconds>(system_clock::now().time_since_epoch()).count();
    uint8_t meta[33]{};
    for (unsigned i = 0; i < 8; ++i) {
        meta[i] = uint8_t(seq >> (8*i));
        meta[i+8] = uint8_t(ns >> (8*i));
    }
    meta[16] = 16;
    std::memcpy(meta+17, zid.id, 16);  // one publisher per session
    Owned<z_owned_bytes_t> payload, attachment;
    check(z_bytes_copy_from_buf(&payload.value, cdr, sizeof(cdr)), "CDR payload");
    check(z_bytes_copy_from_buf(&attachment.value, meta, sizeof(meta)), "attachment");
    z_publisher_put_options_t options;
    z_publisher_put_options_default(&options);
    options.attachment = z_move(attachment.value);
    check(z_publisher_put(pub, z_move(payload.value), &options), "publish /rl/cmd_vel");
}
}  // namespace

int main() try {
    std::cout << "App UID " << geteuid() << std::endl;
#ifdef S1_MODEL_HASH
    std::cout << "policy_sha256=" << S1_MODEL_HASH << std::endl;
#endif
    State state;
    Backend run=select_backend();
    std::cout<<"backend="<<(run==infer?"CPU scalar":"CPU NEON")<<std::endl;
    // Fixed-input check also works on installations without a ROS session.
    Vec check_input=observe(0,0,0,.2f,0);
    Vec result=run(check_input);
    std::cout<<"self-test vx="<<result[0]<<" vy="<<result[1]<<std::endl;
    if(!(result[0]>0 && result[0]<=speed && std::abs(result[1])<=speed))
        throw std::runtime_error("invalid model output");
    const char* endpoint = std::getenv("ZENOH_CONNECT");
    const char* domain_env = std::getenv("ROS_DOMAIN_ID");
    const std::string domain = domain_env ? domain_env : "0";
    if (!endpoint) { std::cout<<"Offline check only"<<std::endl; return 0; }
    if (!*endpoint || domain.empty() || domain.size() > 3 ||
        domain.find_first_not_of("0123456789") != std::string::npos)
        throw std::runtime_error("Set ZENOH_CONNECT and a numeric ROS_DOMAIN_ID");

    Owned<z_owned_config_t> config;
    check(z_config_default(&config.value), "default config");
    check(zp_config_insert(z_loan_mut(config.value), Z_CONFIG_MODE_KEY, "client"), "client mode");
    check(zp_config_insert(z_loan_mut(config.value), Z_CONFIG_CONNECT_KEY, endpoint), "endpoint");
    Owned<z_owned_session_t> session;
    check(z_open(&session.value, z_move(config.value), nullptr), "open Zenoh session");
    const auto* s = z_loan(session.value);
    const auto zid = z_info_zid(s);
    Owned<z_owned_string_t> id;
    check(z_id_to_string(&zid, &id.value), "session ID");
    const auto graph = "@ros2_lv/" + domain + "/" +
        std::string(z_string_data(z_loan(id.value)), z_string_len(z_loan(id.value))) + "/0/";


    Owned<z_owned_publisher_t> pub;
    Owned<z_owned_subscriber_t> poses, goals;
    const auto output=domain+"/rl/cmd_vel"+twist;
    z_view_keyexpr_t key;
    check(z_view_keyexpr_from_str(&key,output.c_str()),"output");
    check(z_declare_publisher(s,&pub.value,z_loan(key),nullptr),"publisher");
    auto subscribe=[&](auto& sub,const std::string& path,auto fn) {
        z_owned_closure_sample_t cb;
        check(z_view_keyexpr_from_str(&key,path.c_str()),"input");
        check(z_closure_sample(&cb,fn,nullptr,&state),"callback");
        check(z_declare_subscriber(s,&sub.value,z_loan(key),z_move(cb),nullptr),"subscriber");
    };
    subscribe(poses,domain+"/odom"+odom,receive<true>);
    subscribe(goals,domain+"/rl/goal"+goal,receive<false>);
    Owned<z_owned_liveliness_token_t> node,writer,reader,target;
    announce(s,&node.value,graph+"0/NN/%/%/s1_policy");
    announce(s,&writer.value,graph+"10/MP/%/%/s1_policy/%rl%cmd_vel"+twist+qos);
    announce(s,&reader.value,graph+"11/MS/%/%/s1_policy/%odom"+odom+qos);
    announce(s,&target.value,graph+"12/MS/%/%/s1_policy/%rl%goal"+goal+qos);
    for(unsigned i=1;i<=400;i++) {
        Vec a{};
        {
            std::lock_guard<std::mutex> guard(state.lock);
            if(state.target && state.frames && Clock::now()-state.last<std::chrono::milliseconds(200))
                a=observe(state.x,state.y,state.yaw,state.gx,state.gy);
            if(i%100==0) std::cout<<"odom="<<state.frames<<" goal="<<state.target<<std::endl;
        }
#ifdef ROBOT_USER_POLICY
        const auto action=robot::step(robot::Policy{run},a,control);
        Vec v{action.x,action.y};
#else
        Vec v=run(a);
#endif
        publish(z_loan(pub.value),zid,i,v);
        z_sleep_ms(50);
    }
    publish(z_loan(pub.value),zid,401,{});
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << std::endl;
    return 1;
}
