import java.net.*;
import java.util.Arrays;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import io.netty.bootstrap.ServerBootstrap;
import io.netty.buffer.Unpooled;
import io.netty.channel.*;
import io.netty.channel.nio.NioIoHandler;
import io.netty.channel.socket.SocketChannel;
import io.netty.channel.socket.nio.NioServerSocketChannel;

class Verify {
    static final int CHUNK=2048;
    static final AtomicInteger produced=new AtomicInteger();
    static void expect(Object got,Object want) {
        if (!java.util.Objects.equals(got,want))
            throw new AssertionError("expected "+want+", got "+got);
    }
    static ChannelFuture offer(Channel channel,byte content) {
        // Calling this on the channel's event loop keeps admission and the write adjacent.
        if (!channel.isWritable()) return null;
        var buf=Unpooled.buffer(CHUNK);
        for (int i=0;i<CHUNK;i++) buf.writeByte(content);
        produced.incrementAndGet();
        return channel.write(buf);
    }
    static void payload(Socket client,byte b) throws Exception {
        byte[] data=client.getInputStream().readNBytes(CHUNK);
        byte[] wanted=new byte[CHUNK];Arrays.fill(wanted,b);
        expect(Arrays.equals(data,wanted),true);
    }
    public static void main(String[] args) throws Exception {
        var parent=new MultiThreadIoEventLoopGroup(1,NioIoHandler.newFactory());
        var child=new MultiThreadIoEventLoopGroup(1,NioIoHandler.newFactory());
        var active=new CompletableFuture<Channel>();
        var signals=new LinkedBlockingQueue<Boolean>();
        Channel server=null;
        try {
            server=new ServerBootstrap().group(parent,child).channel(NioServerSocketChannel.class)
                .childOption(ChannelOption.WRITE_BUFFER_WATER_MARK,new WriteBufferWaterMark(512,1024))
                .childHandler(new ChannelInitializer<SocketChannel>() {
                    @Override protected void initChannel(SocketChannel ch) {
                        ch.pipeline().addLast(new ChannelInboundHandlerAdapter() {
                            @Override public void channelActive(ChannelHandlerContext ctx) {
                                active.complete(ctx.channel());
                                ctx.fireChannelActive();
                            }
                            @Override public void channelWritabilityChanged(ChannelHandlerContext ctx) {
                                signals.add(ctx.channel().isWritable());
                                ctx.fireChannelWritabilityChanged();
                            }
                        });
                    }
                }).bind(new InetSocketAddress("127.0.0.1",0)).sync().channel();
            try(var client=new Socket()) {
                client.connect(server.localAddress(),2000);
                client.setSoTimeout(3000);
                Channel ch=active.get(3,TimeUnit.SECONDS);
                ChannelFuture a=ch.eventLoop().submit(()-> {
                    expect(ch.isWritable(),true);
                    ChannelFuture first=offer(ch,(byte)'A');
                    expect(ch.isWritable(),false);
                    expect(offer(ch,(byte)'B'),null);
                    expect(produced.get(),1);
                    return first;
                }).get(3,TimeUnit.SECONDS);
                expect(signals.poll(3,TimeUnit.SECONDS),false);
                ch.flush();
                a.get(3,TimeUnit.SECONDS);
                payload(client,(byte)'A');
                expect(signals.poll(3,TimeUnit.SECONDS),true);

                ChannelFuture b=ch.eventLoop().submit(()-> {
                    ChannelFuture accepted=offer(ch,(byte)'B');
                    if(accepted==null) throw new AssertionError("producer failed to resume");
                    ch.flush();
                    return accepted;
                }).get(3,TimeUnit.SECONDS);
                b.get(3,TimeUnit.SECONDS);
                payload(client,(byte)'B');
                expect(produced.get(),2);
                ch.close().sync();
                System.out.println("unflushed 2048-byte chunk crossed high watermark; second chunk not generated");
                System.out.println("after flush event writable=true, peer read A then B in exact 2048-byte chunks");
            }
        } finally {
            if(server!=null) server.close().sync();
            child.shutdownGracefully(0,2,TimeUnit.SECONDS).sync();
            parent.shutdownGracefully(0,2,TimeUnit.SECONDS).sync();
        }
    }
}
