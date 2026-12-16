// probe cdr|pattern FILE
// probe pub before|after TOPIC SECONDS PATTERN | probe sub|view TOPIC SECONDS PATTERN [HOLD]
#include "zero_copy.hpp"
#include <algorithm>
#include <deque>
#include <fstream>
#include <sys/resource.h>
#include <thread>
using namespace std::chrono;
using robot::zero_copy::Image;
constexpr unsigned nv12=1280*720*3/2;

static std::vector<uint8_t> load(const char* path) {
    std::ifstream in(path,std::ios::binary);
    std::vector<uint8_t> data(nv12+256);
    if(!in.read(reinterpret_cast<char*>(data.data()),data.size())) throw std::runtime_error("no pattern");
    return data;
}
static double cpu_ms() {
    rusage use{};
    getrusage(RUSAGE_SELF,&use);
    auto ms=[](timeval t){ return t.tv_sec*1e3+t.tv_usec/1e3; };
    return ms(use.ru_utime)+ms(use.ru_stime);
}
static long median(std::vector<long> values) {
    if(values.empty()) return -1;
    std::sort(values.begin(),values.end());
    return values[values.size()/2];
}
static long percentile99(std::vector<long> values) {
    if(values.empty()) return -1;
    std::sort(values.begin(),values.end());
    return values[values.size()*99/100];
}
static int64_t wall() { return duration_cast<nanoseconds>(system_clock::now().time_since_epoch()).count(); }

static int check_cdr() {
    int n=0;
    for(size_t name=0;name<9;++name) for(size_t enc=0;enc<9;++enc) for(size_t size:{0,1,2,3,4,5,4096}) {
        Image msg{};
        msg.header.stamp.sec=1700000000+name; msg.header.stamp.nanosec=999999999;
        msg.header.frame_id=std::string(name,'f'); msg.encoding=std::string(enc,'e');
        msg.height=720; msg.width=1280; msg.step=1280; msg.is_bigendian=enc&1;
        for(size_t i=0;i<size;++i) msg.data.push_back(i*7+name);
        auto expected=lwrcl::Serialization<Image>::serialize_to_vector(msg);
        std::vector<uint8_t> actual(robot::zero_copy::detail::write(nullptr,msg,size)+size,0xaa);
        auto at=robot::zero_copy::detail::write(actual.data(),msg,size);
        std::copy(msg.data.begin(),msg.data.end(),actual.begin()+at);
        if(actual!=expected) { std::cout<<"CDR differs: frame_id="<<name<<" encoding="<<enc<<" data="<<size<<'\n'; return 1; }
        robot::zero_copy::ImageView view{zenoh::Bytes(actual)};
        if(view.info.header.frame_id!=msg.header.frame_id || view.info.encoding!=msg.encoding || view.size!=size ||
           view.info.step!=1280 || !std::equal(msg.data.begin(),msg.data.end(),view.pixels)) return 1;
        for(size_t cut=0;cut<at;++cut) { // truncated messages must be rejected
            bool rejected=false;
            try { robot::zero_copy::ImageView{zenoh::Bytes(std::vector<uint8_t>(actual.begin(),actual.begin()+cut))}; }
            catch(const std::exception&) { rejected=true; }
            if(!rejected) return 1;
        }
        ++n;
    }
    std::cout<<"cdr equal="<<n<<std::endl;
    return 0;
}

int main(int argc,char** argv) {
    const std::string role=argc>1?argv[1]:"";
    if(role=="cdr") return check_cdr();
    if(role=="pattern") {
        std::ofstream out(argv[2],std::ios::binary);
        for(uint32_t i=0;i<nv12+256;++i) out.put(char((i*2654435761u)>>13));
        return 0;
    }
    if(argc<5) return 2;
    rclcpp::init(argc,argv);
    auto node=std::make_shared<rclcpp::Node>("probe_"+role,"/zc");
    if(role=="pub") {
        const bool after=std::string(argv[2])=="after";
        const auto source=load(argv[5]);
        std::optional<robot::zero_copy::ImagePublisher> fresh;
        std::shared_ptr<rclcpp::Publisher<Image>> old;
        if(after) fresh.emplace(*node,argv[3],rclcpp::QoS(5));
        else old=node->create_publisher<Image>(argv[3],5);
        auto listeners=[&]{ return after ? fresh->get_subscription_count() : old->get_subscription_count(); };
        for(int i=0;i<100 && !listeners();++i) std::this_thread::sleep_for(100ms);
        const int matched=listeners();
        std::this_thread::sleep_for(500ms);
        Image msg{};
        msg.width=1280; msg.height=720; msg.step=1280; msg.encoding="nv12";
        std::vector<long> hold,total;
        int shared=0;
        const int frames=std::atoi(argv[4])*30;
        const double start=cpu_ms();
        auto next=steady_clock::now();
        for(int seq=0;seq<frames;++seq) {
            const auto stamp=wall();
            const auto begin=steady_clock::now();
            msg.header.stamp.sec=stamp/1000000000; msg.header.stamp.nanosec=stamp%1000000000;
            msg.header.frame_id=std::to_string(seq);
            const auto* pixels=source.data()+seq%256;
            steady_clock::time_point released;
            if(after) {
                auto loan=fresh->loan(msg,nv12);
                std::memcpy(loan.pixels(),pixels,nv12);
                released=steady_clock::now();
                shared+=loan.shared();
                fresh->publish(std::move(loan));
            } else {
                msg.data.assign(pixels,pixels+nv12);
                released=steady_clock::now();
                old->publish(msg);
            }
            total.push_back(duration_cast<microseconds>(steady_clock::now()-begin).count());
            hold.push_back(duration_cast<microseconds>(released-begin).count());
            std::this_thread::sleep_until(next+=33333us);
        }
        const double used=cpu_ms()-start;
        std::this_thread::sleep_for(500ms);
        std::cout<<"pub "<<argv[2]<<" matched="<<matched<<" sent="<<frames<<" direct_shm="<<shared
            <<" hal_hold_us="<<median(hold)<<" publish_total_us="<<median(total)<<" p99_us="<<percentile99(total)
            <<" cpu_us_per_frame="<<long(used*1e3/frames)<<std::endl;
    } else {
        const auto source=load(argv[4]);
        const size_t keep=argc>5?std::atoi(argv[5]):0;
        std::mutex lock;
        std::deque<robot::zero_copy::ImageView> held;
        std::vector<long> latency;
        int got=0,bad=0,lost=0,shared=0,last=-1;
        auto check=[&](const Image& info,const uint8_t* pixels,size_t size,int64_t now) {
            const int seq=std::atoi(info.header.frame_id.c_str());
            ++got;
            lost+=seq-last-1;
            last=seq;
            latency.push_back((now-info.header.stamp.sec*1000000000LL-info.header.stamp.nanosec)/1000);
            bad+=size!=nv12 || info.encoding!="nv12" || info.width!=1280 || info.height!=720 ||
                std::memcmp(pixels,source.data()+seq%256,nv12)!=0;
        };
        std::shared_ptr<rclcpp::Subscription<Image>> copied;
        std::optional<robot::zero_copy::ImageSubscription> viewed;
        if(role=="view") viewed.emplace(*node,argv[2],rclcpp::QoS(5),[&](robot::zero_copy::ImageView view) {
            const auto now=wall();
            std::lock_guard<std::mutex> guard(lock);
            check(view.info,view.pixels,view.size,now);
            shared+=view.shared();
            // Held frames must never be overwritten by later ones.
            if(keep) held.push_back(std::move(view));
            if(held.size()>keep) {
                auto& old=held.front();
                bad+=std::memcmp(old.pixels,source.data()+std::atoi(old.info.header.frame_id.c_str())%256,nv12)!=0;
                held.pop_front();
            }
        });
        else copied=node->create_subscription<Image>(argv[2],5,[&](Image::SharedPtr msg) {
            check(*msg,msg->data.data(),msg->data.size(),wall());
        });
        const auto end=steady_clock::now()+seconds(std::atoi(argv[3]));
        const double start=cpu_ms();
        std::thread spinner([&]{ if(copied) rclcpp::spin(node); });
        std::this_thread::sleep_until(end);
        const double used=cpu_ms()-start;
        {
            std::lock_guard<std::mutex> guard(lock);
            std::cout<<role<<" got="<<got<<" bad="<<bad<<" lost="<<lost<<" shm="<<shared<<" latency_us="<<median(latency)
            <<" p99_us="<<percentile99(latency)<<" cpu_us_per_frame="<<(got?long(used*1e3/got):-1)<<std::endl;
        }
        viewed.reset(); // no callback runs after this
        held.clear();
        rclcpp::shutdown();
        spinner.join();
        return 0;
    }
    rclcpp::shutdown();
}
