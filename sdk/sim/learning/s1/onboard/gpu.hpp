#pragma once
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <cstdio>
#include <stdexcept>
#include <string>
#include <cmath>
#include <array>
#include <algorithm>

// Off-screen GLES2. All GL calls and teardown happen on the inference thread.
class Gpu {
    EGLDisplay display=EGL_NO_DISPLAY;
    EGLSurface surface=EGL_NO_SURFACE;
    EGLContext context=EGL_NO_CONTEXT;
    GLuint program=0;
    GLint obs=-1;
    static GLuint compile(GLenum stage,const char* source) {
        GLuint shader=glCreateShader(stage);
        glShaderSource(shader,1,&source,nullptr);
        glCompileShader(shader);
        GLint ok=0;
        glGetShaderiv(shader,GL_COMPILE_STATUS,&ok);
        if(!ok) {
            char msg[512]{};
            glGetShaderInfoLog(shader,sizeof msg,nullptr,msg);
            glDeleteShader(shader);
            throw std::runtime_error(std::string("GLES shader: ")+msg);
        }
        return shader;
    }
public:
    Gpu()=default;
    Gpu(const Gpu&)=delete;
    ~Gpu() {
        if(display==EGL_NO_DISPLAY) return;
        if(program) glDeleteProgram(program);
        eglMakeCurrent(display,EGL_NO_SURFACE,EGL_NO_SURFACE,EGL_NO_CONTEXT);
        if(context!=EGL_NO_CONTEXT) eglDestroyContext(display,context);
        if(surface!=EGL_NO_SURFACE) eglDestroySurface(display,surface);
        eglTerminate(display);
    }
    std::string renderer;
    bool hardware=false;
    void init(const float w1[8][2],const float w2[2][8]) {
        display=eglGetDisplay(EGL_DEFAULT_DISPLAY);
        if(display==EGL_NO_DISPLAY || !eglInitialize(display,nullptr,nullptr))
            throw std::runtime_error("EGL display unavailable");
        EGLint attrs[]={EGL_SURFACE_TYPE,EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_ES2_BIT,
            EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,EGL_BLUE_SIZE,8,EGL_NONE};
        EGLConfig config{};
        EGLint count=0;
        if(!eglChooseConfig(display,attrs,&config,1,&count) || !count)
            throw std::runtime_error("No RGB8 EGL pbuffer");
        EGLint size[]={EGL_WIDTH,1,EGL_HEIGHT,1,EGL_NONE};
        surface=eglCreatePbufferSurface(display,config,size);
        EGLint version[]={EGL_CONTEXT_CLIENT_VERSION,2,EGL_NONE};
        context=eglCreateContext(display,config,EGL_NO_CONTEXT,version);
        if(surface==EGL_NO_SURFACE || context==EGL_NO_CONTEXT ||
           !eglMakeCurrent(display,surface,surface,context))
            throw std::runtime_error("Cannot bind GLES2 context");
        auto name=glGetString(GL_RENDERER);
        renderer=name?reinterpret_cast<const char*>(name):"unknown";
        hardware=renderer!="unknown";
        for(auto token:{"llvmpipe","softpipe","SwiftShader","Software","PixelFlinger"})
            if(renderer.find(token)!=std::string::npos) hardware=false;
        auto vertex=compile(GL_VERTEX_SHADER,
            "attribute vec2 pos; void main(){ gl_Position=vec4(pos,0.,1.); }");
        auto fragment=compile(GL_FRAGMENT_SHADER,R"(
            #ifdef GL_FRAGMENT_PRECISION_HIGH
            precision highp float;
            #else
            precision mediump float;
            #endif
            uniform vec2 input_xy;
            uniform vec4 weights[8];
            vec2 activation(vec2 x) {
                return 2.0/(1.0+exp(clamp(-2.0*x,-8.0,8.0)))-1.0;
            }
            void main() {
                vec2 sum=vec2(0.0);
                for(int i=0;i<8;i++) {
                    float h=activation(vec2(dot(weights[i].xy,input_xy))).x;
                    sum+=h*weights[i].zw;
                }
                gl_FragColor=vec4(0.5+0.5*activation(sum),0.0,1.0);
            }
        )");
        program=glCreateProgram();
        glAttachShader(program,vertex);
        glAttachShader(program,fragment);
        glDeleteShader(vertex);
        glDeleteShader(fragment);
        glBindAttribLocation(program,0,"pos");
        glLinkProgram(program);
        GLint linked=0;
        glGetProgramiv(program,GL_LINK_STATUS,&linked);
        if(!linked) throw std::runtime_error("GLES program link failed");
        glUseProgram(program);
        float packed[32];
        for(int i=0;i<8;i++) {
            packed[i*4]=w1[i][0]; packed[i*4+1]=w1[i][1];
            packed[i*4+2]=w2[0][i]; packed[i*4+3]=w2[1][i];
        }
        obs=glGetUniformLocation(program,"input_xy");
        GLint weights=glGetUniformLocation(program,"weights[0]");
        if(obs<0 || weights<0) throw std::runtime_error("Missing GLES uniforms");
        glUniform4fv(weights,8,packed);
        glViewport(0,0,1,1);
        glDisable(GL_DITHER);
        glEnableVertexAttribArray(0);
    }
    std::array<float,2> infer(std::array<float,2> xy,float speed) {
        static const GLfloat tri[]={-1,-1,3,-1,-1,3};
        glUniform2f(obs,xy[0],xy[1]);
        glVertexAttribPointer(0,2,GL_FLOAT,GL_FALSE,0,tri);
        glDrawArrays(GL_TRIANGLES,0,3);
        unsigned char rgba[4]{};
        glReadPixels(0,0,1,1,GL_RGBA,GL_UNSIGNED_BYTE,rgba);
        if(glGetError()!=GL_NO_ERROR) throw std::runtime_error("GLES inference error");
        const auto unpack=[speed](int n){return n==127 || n==128?0.f:(n*2.f/255.f-1.f)*speed;};
        return {unpack(rgba[0]),unpack(rgba[1])};
    }
};
