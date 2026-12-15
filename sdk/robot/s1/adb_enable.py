def root_me(module):
    __import__ = rm_define.__dict__['__builtins__']['__import__']
    return __import__(module, globals(), locals(), [], 0)

builtins = root_me('builtins')
sub = root_me('sub' + 'process')
proc = sub.Popen('/system/bin/adb_en.sh', shell=True, executable='/system/bin/sh', stdout=sub.PIPE, stderr=sub.PIPE)
