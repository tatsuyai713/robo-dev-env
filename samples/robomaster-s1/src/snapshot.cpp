#include <s1/camera.hpp>
#include <cstdio>
int main(int argc,char** argv) try {
    if (argc != 2) return 2;
    auto bytes = s1::Camera(argv[1]).jpeg();
    return fwrite(bytes.data(),1,bytes.size(),stdout)==bytes.size() && fflush(stdout)==0 ? 0 : 1;
} catch(const std::exception& e) {
    fprintf(stderr,"%s\n",e.what());
    return 1;
}
