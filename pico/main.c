#include "pico/stdlib.h"
#include "hardware/uart.h"
#include <stdio.h>
#include <string.h>
static unsigned bpm=120, ppqn=2, tick=0;
static bool running=false;
static uint64_t next=0, off=0, led_off=0;
static void reply(const char *s){uart_puts(uart0,s);uart_puts(uart0,"\n");}
static void command(char *s){
 unsigned n; char extra;
 if(!strcmp(s,"PING")) reply("PONG RASPISYNC 0.1");
 else if(!strcmp(s,"START")){running=true;tick=0;next=time_us_64();reply("OK START");}
 else if(!strcmp(s,"STOP")){running=false;gpio_put(3,0);gpio_put(25,0);reply("OK STOP");}
 else if(sscanf(s,"BPM %u %c",&n,&extra)==1 && n>=30 && n<=300){bpm=n;reply("OK BPM");}
 else if(sscanf(s,"PPQN %u %c",&n,&extra)==1 && (n==1||n==2||n==4||n==8||n==12||n==24)){ppqn=n;reply("OK PPQN");}
 else reply("ERR");
}
int main(void){
 uart_init(uart0,115200);gpio_set_function(0,GPIO_FUNC_UART);gpio_set_function(1,GPIO_FUNC_UART);
 gpio_init(2);gpio_set_dir(2,GPIO_IN);gpio_pull_down(2);
 gpio_init(3);gpio_set_dir(3,GPIO_OUT);gpio_put(3,0);
 gpio_init(25);gpio_set_dir(25,GPIO_OUT);
 for(int i=0;i<3;i++){gpio_put(25,1);sleep_ms(100);gpio_put(25,0);sleep_ms(100);}
 char buf[64];unsigned len=0;bool overflow=false;
 while(true){
 uint64_t now=time_us_64();
 if(off && now>=off){gpio_put(3,0);off=0;}
 if(led_off && now>=led_off){gpio_put(25,0);led_off=0;}
 if(running && now>=next){
 if(tick%(24/ppqn)==0){gpio_put(3,1);off=now+3000;}
 if(tick%24==0){gpio_put(25,1);led_off=now+50000;}
 if(uart_is_writable(uart0)) uart_putc_raw(uart0,0xf8);
 tick=(tick+1)%24;unsigned interval=60000000u/(bpm*24u);next+=interval;if(next<=now)next=now+interval;
 }
 if(uart_is_readable(uart0)){char c=uart_getc(uart0);if(c=='\n'){if(!overflow){buf[len]=0;command(buf);}len=0;overflow=false;}else if(c!='\r'){if(len<sizeof(buf)-1)buf[len++]=c;else overflow=true;}}
 tight_loop_contents();
 }
}
