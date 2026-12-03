
g1-ram.bin:     file format binary


Disassembly of section .data:

20000800 <.data>:
20000800:	ff4f 2800 	vsub.i8	d18, d15, d0
20000804:	d1fa      	bne.n	0x200007fc
20000806:	b004      	add	sp, #16
20000808:	bd70      	pop	{r4, r5, r6, pc}
2000080a:	b57f      	push	{r0, r1, r2, r3, r4, r5, r6, lr}
2000080c:	4605      	mov	r5, r0
2000080e:	f7ff ff23 	bl	0x20000658
20000812:	2601      	movs	r6, #1
20000814:	2335      	movs	r3, #53	; 0x35
20000816:	4604      	mov	r4, r0
20000818:	f88d 3008 	strb.w	r3, [sp, #8]
2000081c:	9600      	str	r6, [sp, #0]
2000081e:	ab03      	add	r3, sp, #12
20000820:	4632      	mov	r2, r6
20000822:	a902      	add	r1, sp, #8
20000824:	4628      	mov	r0, r5
20000826:	f7ff fe8a 	bl	0x2000053e
2000082a:	f89d 300c 	ldrb.w	r3, [sp, #12]
2000082e:	ea44 2403 	orr.w	r4, r4, r3, lsl #8
20000832:	b2a4      	uxth	r4, r4
20000834:	05a3      	lsls	r3, r4, #22
20000836:	d414      	bmi.n	0x20000862
20000838:	f444 7400 	orr.w	r4, r4, #512	; 0x200
2000083c:	f7ff ff1c 	bl	0x20000678
20000840:	f88d 400d 	strb.w	r4, [sp, #13]
20000844:	2203      	movs	r2, #3
20000846:	0a24      	lsrs	r4, r4, #8
20000848:	a903      	add	r1, sp, #12
2000084a:	4628      	mov	r0, r5
2000084c:	f88d 600c 	strb.w	r6, [sp, #12]
20000850:	f88d 400e 	strb.w	r4, [sp, #14]
20000854:	f7ff fe58 	bl	0x20000508
20000858:	4628      	mov	r0, r5
2000085a:	f7ff ff21 	bl	0x200006a0
2000085e:	2800      	cmp	r0, #0
20000860:	d1fa      	bne.n	0x20000858
20000862:	23b7      	movs	r3, #183	; 0xb7
20000864:	4628      	mov	r0, r5
20000866:	f88d 300c 	strb.w	r3, [sp, #12]
2000086a:	f7ff ff05 	bl	0x20000678
2000086e:	2201      	movs	r2, #1
20000870:	a903      	add	r1, sp, #12
20000872:	4628      	mov	r0, r5
20000874:	f7ff fe48 	bl	0x20000508
20000878:	4628      	mov	r0, r5
2000087a:	f7ff ff11 	bl	0x200006a0
2000087e:	2800      	cmp	r0, #0
20000880:	d1fa      	bne.n	0x20000878
20000882:	b004      	add	sp, #16
20000884:	bd70      	pop	{r4, r5, r6, pc}
20000886:	2301      	movs	r3, #1
20000888:	b513      	push	{r0, r1, r4, lr}
2000088a:	2202      	movs	r2, #2
2000088c:	f88d 1005 	strb.w	r1, [sp, #5]
20000890:	a901      	add	r1, sp, #4
20000892:	4604      	mov	r4, r0
20000894:	f88d 3004 	strb.w	r3, [sp, #4]
20000898:	f7ff fe36 	bl	0x20000508
2000089c:	4620      	mov	r0, r4
2000089e:	f7ff feff 	bl	0x200006a0
200008a2:	2800      	cmp	r0, #0
200008a4:	d1fa      	bne.n	0x2000089c
200008a6:	b002      	add	sp, #8
200008a8:	bd10      	pop	{r4, pc}
200008aa:	b538      	push	{r3, r4, r5, lr}
200008ac:	4605      	mov	r5, r0
200008ae:	f7ff fed3 	bl	0x20000658
200008b2:	0643      	lsls	r3, r0, #25
200008b4:	d40a      	bmi.n	0x200008cc
200008b6:	4604      	mov	r4, r0
200008b8:	4628      	mov	r0, r5
200008ba:	f7ff fedd 	bl	0x20000678
200008be:	f044 0140 	orr.w	r1, r4, #64	; 0x40
200008c2:	4628      	mov	r0, r5
200008c4:	e8bd 4038 	ldmia.w	sp!, {r3, r4, r5, lr}
200008c8:	b2c9      	uxtb	r1, r1
200008ca:	e7dc      	b.n	0x20000886
200008cc:	bd38      	pop	{r3, r4, r5, pc}
200008ce:	b537      	push	{r0, r1, r2, r4, r5, lr}
200008d0:	4604      	mov	r4, r0
200008d2:	f7ff fed1 	bl	0x20000678
200008d6:	4620      	mov	r0, r4
200008d8:	f7ff febe 	bl	0x20000658
200008dc:	f000 0103 	and.w	r1, r0, #3
200008e0:	4620      	mov	r0, r4
200008e2:	f7ff ffd0 	bl	0x20000886
200008e6:	4620      	mov	r0, r4
200008e8:	f7ff fec6 	bl	0x20000678
200008ec:	f240 2331 	movw	r3, #561	; 0x231
200008f0:	ad02      	add	r5, sp, #8
200008f2:	f825 3d04 	strh.w	r3, [r5, #-4]!
200008f6:	2202      	movs	r2, #2
200008f8:	4629      	mov	r1, r5
200008fa:	4620      	mov	r0, r4
200008fc:	f7ff fe04 	bl	0x20000508
20000900:	4620      	mov	r0, r4
20000902:	f7ff fecd 	bl	0x200006a0
20000906:	2800      	cmp	r0, #0
20000908:	d1fa      	bne.n	0x20000900
2000090a:	4620      	mov	r0, r4
2000090c:	f7ff feb4 	bl	0x20000678
20000910:	2311      	movs	r3, #17
20000912:	2202      	movs	r2, #2
20000914:	4629      	mov	r1, r5
20000916:	4620      	mov	r0, r4
20000918:	f8ad 3004 	strh.w	r3, [sp, #4]
2000091c:	f7ff fdf4 	bl	0x20000508
20000920:	4620      	mov	r0, r4
20000922:	f7ff febd 	bl	0x200006a0
20000926:	2800      	cmp	r0, #0
20000928:	d1fa      	bne.n	0x20000920
2000092a:	23b7      	movs	r3, #183	; 0xb7
2000092c:	4620      	mov	r0, r4
2000092e:	f88d 3004 	strb.w	r3, [sp, #4]
20000932:	f7ff fea1 	bl	0x20000678
20000936:	2201      	movs	r2, #1
20000938:	4629      	mov	r1, r5
2000093a:	4620      	mov	r0, r4
2000093c:	f7ff fde4 	bl	0x20000508
20000940:	4620      	mov	r0, r4
20000942:	f7ff fead 	bl	0x200006a0
20000946:	2800      	cmp	r0, #0
20000948:	d1fa      	bne.n	0x20000940
2000094a:	b003      	add	sp, #12
2000094c:	bd30      	pop	{r4, r5, pc}
2000094e:	b537      	push	{r0, r1, r2, r4, r5, lr}
20000950:	4604      	mov	r4, r0
20000952:	f7ff fed9 	bl	0x20000708
20000956:	4620      	mov	r0, r4
20000958:	f7ff fe8e 	bl	0x20000678
2000095c:	4620      	mov	r0, r4
2000095e:	f7ff fe7b 	bl	0x20000658
20000962:	f000 0103 	and.w	r1, r0, #3
20000966:	4620      	mov	r0, r4
20000968:	f7ff ff8d 	bl	0x20000886
2000096c:	4620      	mov	r0, r4
2000096e:	f7ff fe83 	bl	0x20000678
20000972:	f240 2331 	movw	r3, #561	; 0x231
20000976:	ad02      	add	r5, sp, #8
20000978:	f825 3d04 	strh.w	r3, [r5, #-4]!
2000097c:	2202      	movs	r2, #2
2000097e:	4629      	mov	r1, r5
20000980:	4620      	mov	r0, r4
20000982:	f7ff fdc1 	bl	0x20000508
20000986:	4620      	mov	r0, r4
20000988:	f7ff fe8a 	bl	0x200006a0
2000098c:	2800      	cmp	r0, #0
2000098e:	d1fa      	bne.n	0x20000986
20000990:	2311      	movs	r3, #17
20000992:	4620      	mov	r0, r4
20000994:	f8ad 3004 	strh.w	r3, [sp, #4]
20000998:	f7ff fe6e 	bl	0x20000678
2000099c:	2202      	movs	r2, #2
2000099e:	4629      	mov	r1, r5
200009a0:	4620      	mov	r0, r4
200009a2:	f7ff fdb1 	bl	0x20000508
200009a6:	4620      	mov	r0, r4
200009a8:	f7ff fe7a 	bl	0x200006a0
200009ac:	2800      	cmp	r0, #0
200009ae:	d1fa      	bne.n	0x200009a6
200009b0:	23b7      	movs	r3, #183	; 0xb7
200009b2:	4620      	mov	r0, r4
200009b4:	f88d 3004 	strb.w	r3, [sp, #4]
200009b8:	f7ff fe5e 	bl	0x20000678
200009bc:	2201      	movs	r2, #1
200009be:	4629      	mov	r1, r5
200009c0:	4620      	mov	r0, r4
200009c2:	f7ff fda1 	bl	0x20000508
200009c6:	4620      	mov	r0, r4
200009c8:	f7ff fe6a 	bl	0x200006a0
200009cc:	2800      	cmp	r0, #0
200009ce:	d1fa      	bne.n	0x200009c6
200009d0:	b003      	add	sp, #12
200009d2:	bd30      	pop	{r4, r5, pc}
200009d4:	b513      	push	{r0, r1, r4, lr}
200009d6:	4b1b      	ldr	r3, [pc, #108]	; (0x20000a44)
200009d8:	f04f 5450 	mov.w	r4, #872415232	; 0x34000000
200009dc:	f893 3051 	ldrb.w	r3, [r3, #81]	; 0x51
200009e0:	a901      	add	r1, sp, #4
200009e2:	f88d 3004 	strb.w	r3, [sp, #4]
200009e6:	2300      	movs	r3, #0
200009e8:	f88d 3005 	strb.w	r3, [sp, #5]
200009ec:	f88d 3006 	strb.w	r3, [sp, #6]
200009f0:	2308      	movs	r3, #8
200009f2:	6023      	str	r3, [r4, #0]
200009f4:	2310      	movs	r3, #16
200009f6:	4620      	mov	r0, r4
200009f8:	6023      	str	r3, [r4, #0]
200009fa:	f000 ff05 	bl	0x20001808
200009fe:	f3ef 8010 	mrs	r0, PRIMASK
20000a02:	f04f 0101 	mov.w	r1, #1
20000a06:	f381 8810 	msr	PRIMASK, r1
20000a0a:	f04f 43a0 	mov.w	r3, #1342177280	; 0x50000000
20000a0e:	681a      	ldr	r2, [r3, #0]
20000a10:	f422 42c0 	bic.w	r2, r2, #24576	; 0x6000
20000a14:	601a      	str	r2, [r3, #0]
20000a16:	f380 8810 	msr	PRIMASK, r0
20000a1a:	695a      	ldr	r2, [r3, #20]
20000a1c:	f8d3 30f0 	ldr.w	r3, [r3, #240]	; 0xf0
20000a20:	f412 4f00 	tst.w	r2, #32768	; 0x8000
20000a24:	bf14      	ite	ne
20000a26:	f44f 6260 	movne.w	r2, #3584	; 0xe00
20000a2a:	f44f 6280 	moveq.w	r2, #1024	; 0x400
20000a2e:	6863      	ldr	r3, [r4, #4]
20000a30:	f423 6360 	bic.w	r3, r3, #3584	; 0xe00
20000a34:	4313      	orrs	r3, r2
20000a36:	6063      	str	r3, [r4, #4]
20000a38:	6863      	ldr	r3, [r4, #4]
20000a3a:	f443 7380 	orr.w	r3, r3, #256	; 0x100
20000a3e:	6063      	str	r3, [r4, #4]
20000a40:	b002      	add	sp, #8
20000a42:	bd10      	pop	{r4, pc}
20000a44:	4ae8      	ldr	r2, [pc, #928]	; (0x20000de8)
20000a46:	2000      	movs	r0, #0
20000a48:	2000      	movs	r0, #0
20000a4a:	4770      	bx	lr
20000a4c:	4770      	bx	lr
20000a4e:	4770      	bx	lr
20000a50:	2806      	cmp	r0, #6
20000a52:	e92d 4ff8 	stmdb	sp!, {r3, r4, r5, r6, r7, r8, r9, sl, fp, lr}
20000a56:	4606      	mov	r6, r0
20000a58:	bf13      	iteet	ne
20000a5a:	f44f 6880 	movne.w	r8, #1024	; 0x400
20000a5e:	f44f 6860 	moveq.w	r8, #3584	; 0xe00
20000a62:	f44f 5980 	moveq.w	r9, #4096	; 0x1000
20000a66:	f04f 0900 	movne.w	r9, #0
20000a6a:	2502      	movs	r5, #2
20000a6c:	2300      	movs	r3, #0
20000a6e:	f04f 4aa0 	mov.w	sl, #1342177280	; 0x50000000
20000a72:	4f17      	ldr	r7, [pc, #92]	; (0x20000ad0)
20000a74:	18fa      	adds	r2, r7, r3
20000a76:	f892 2080 	ldrb.w	r2, [r2, #128]	; 0x80
20000a7a:	b30a      	cbz	r2, 0x20000ac0
20000a7c:	f3ef 8b10 	mrs	fp, PRIMASK
20000a80:	f04f 0101 	mov.w	r1, #1
20000a84:	f381 8810 	msr	PRIMASK, r1
20000a88:	2b00      	cmp	r3, #0
20000a8a:	bf0c      	ite	eq
20000a8c:	f04f 5460 	moveq.w	r4, #939524096	; 0x38000000
20000a90:	f04f 5450 	movne.w	r4, #872415232	; 0x34000000
20000a94:	eb07 1283 	add.w	r2, r7, r3, lsl #6
20000a98:	6892      	ldr	r2, [r2, #8]
20000a9a:	4631      	mov	r1, r6
20000a9c:	4620      	mov	r0, r4
20000a9e:	4790      	blx	r2
20000aa0:	f38b 8810 	msr	PRIMASK, fp
20000aa4:	f8da 30f0 	ldr.w	r3, [sl, #240]	; 0xf0
20000aa8:	6863      	ldr	r3, [r4, #4]
20000aaa:	f423 6360 	bic.w	r3, r3, #3584	; 0xe00
20000aae:	ea43 0308 	orr.w	r3, r3, r8
20000ab2:	6063      	str	r3, [r4, #4]
20000ab4:	6923      	ldr	r3, [r4, #16]
20000ab6:	f423 43e0 	bic.w	r3, r3, #28672	; 0x7000
20000aba:	ea43 0309 	orr.w	r3, r3, r9
20000abe:	6123      	str	r3, [r4, #16]
20000ac0:	2301      	movs	r3, #1
20000ac2:	429d      	cmp	r5, r3
20000ac4:	d101      	bne.n	0x20000aca
20000ac6:	e8bd 8ff8 	ldmia.w	sp!, {r3, r4, r5, r6, r7, r8, r9, sl, fp, pc}
20000aca:	461d      	mov	r5, r3
20000acc:	e7d2      	b.n	0x20000a74
20000ace:	bf00      	nop
20000ad0:	4ae8      	ldr	r2, [pc, #928]	; (0x20000e74)
20000ad2:	2000      	movs	r0, #0
20000ad4:	f1b0 6f80 	cmp.w	r0, #67108864	; 0x4000000
20000ad8:	d216      	bcs.n	0x20000b08
20000ada:	f1b0 7f00 	cmp.w	r0, #33554432	; 0x2000000
20000ade:	4a0b      	ldr	r2, [pc, #44]	; (0x20000b0c)
20000ae0:	d30c      	bcc.n	0x20000afc
20000ae2:	f892 3081 	ldrb.w	r3, [r2, #129]	; 0x81
20000ae6:	b13b      	cbz	r3, 0x20000af8
20000ae8:	6d93      	ldr	r3, [r2, #88]	; 0x58
20000aea:	f100 50f0 	add.w	r0, r0, #503316480	; 0x1e000000
20000aee:	ebb3 0fc0 	cmp.w	r3, r0, lsl #3
20000af2:	bf2c      	ite	cs
20000af4:	2301      	movcs	r3, #1
20000af6:	2300      	movcc	r3, #0
20000af8:	4618      	mov	r0, r3
20000afa:	4770      	bx	lr
20000afc:	f892 3080 	ldrb.w	r3, [r2, #128]	; 0x80
20000b00:	2b00      	cmp	r3, #0
20000b02:	d0f9      	beq.n	0x20000af8
20000b04:	6993      	ldr	r3, [r2, #24]
20000b06:	e7f2      	b.n	0x20000aee
20000b08:	2300      	movs	r3, #0
20000b0a:	e7f5      	b.n	0x20000af8
20000b0c:	4ae8      	ldr	r2, [pc, #928]	; (0x20000eb0)
20000b0e:	2000      	movs	r0, #0
20000b10:	f1b0 7f00 	cmp.w	r0, #33554432	; 0x2000000
20000b14:	e92d 43f8 	stmdb	sp!, {r3, r4, r5, r6, r7, r8, r9, lr}
20000b18:	bf34      	ite	cc
20000b1a:	f04f 5460 	movcc.w	r4, #939524096	; 0x38000000
20000b1e:	f04f 5450 	movcs.w	r4, #872415232	; 0x34000000
20000b22:	4690      	mov	r8, r2
20000b24:	f114 4948 	adds.w	r9, r4, #3355443200	; 0xc8000000
20000b28:	bf18      	it	ne
20000b2a:	f04f 0901 	movne.w	r9, #1
20000b2e:	f1b0 7f00 	cmp.w	r0, #33554432	; 0x2000000
20000b32:	4605      	mov	r5, r0
20000b34:	bf28      	it	cs
20000b36:	f100 457e 	addcs.w	r5, r0, #4261412864	; 0xfe000000
20000b3a:	4620      	mov	r0, r4
20000b3c:	460e      	mov	r6, r1
20000b3e:	f001 0703 	and.w	r7, r1, #3
20000b42:	f7ff fd99 	bl	0x20000678
20000b46:	2308      	movs	r3, #8
20000b48:	f1b8 0f80 	cmp.w	r8, #128	; 0x80
20000b4c:	bf28      	it	cs
20000b4e:	f04f 0880 	movcs.w	r8, #128	; 0x80
20000b52:	6023      	str	r3, [r4, #0]
20000b54:	4b3b      	ldr	r3, [pc, #236]	; (0x20000c44)
20000b56:	b2ea      	uxtb	r2, r5
20000b58:	eb03 1389 	add.w	r3, r3, r9, lsl #6
20000b5c:	f5c2 7280 	rsb	r2, r2, #256	; 0x100
20000b60:	f893 e016 	ldrb.w	lr, [r3, #22]
20000b64:	4542      	cmp	r2, r8
20000b66:	bf28      	it	cs
20000b68:	4642      	movcs	r2, r8
20000b6a:	f893 c011 	ldrb.w	ip, [r3, #17]
20000b6e:	f1be 0f00 	cmp.w	lr, #0
20000b72:	d033      	beq.n	0x20000bdc
20000b74:	f893 3024 	ldrb.w	r3, [r3, #36]	; 0x24
20000b78:	ba2d      	rev	r5, r5
20000b7a:	f1bc 0f01 	cmp.w	ip, #1
20000b7e:	bf1a      	itte	ne
20000b80:	f025 05ff 	bicne.w	r5, r5, #255	; 0xff
20000b84:	431d      	orrne	r5, r3
20000b86:	7623      	strbeq	r3, [r4, #24]
20000b88:	61a5      	str	r5, [r4, #24]
20000b8a:	b14f      	cbz	r7, 0x20000ba0
20000b8c:	f1c7 0304 	rsb	r3, r7, #4
20000b90:	2700      	movs	r7, #0
20000b92:	42ba      	cmp	r2, r7
20000b94:	d004      	beq.n	0x20000ba0
20000b96:	5df0      	ldrb	r0, [r6, r7]
20000b98:	3701      	adds	r7, #1
20000b9a:	42bb      	cmp	r3, r7
20000b9c:	7620      	strb	r0, [r4, #24]
20000b9e:	d1f8      	bne.n	0x20000b92
20000ba0:	1bd3      	subs	r3, r2, r7
20000ba2:	f033 0303 	bics.w	r3, r3, #3
20000ba6:	d009      	beq.n	0x20000bbc
20000ba8:	19f0      	adds	r0, r6, r7
20000baa:	f104 0c18 	add.w	ip, r4, #24
20000bae:	441f      	add	r7, r3
20000bb0:	19f5      	adds	r5, r6, r7
20000bb2:	4661      	mov	r1, ip
20000bb4:	c808      	ldmia	r0!, {r3}
20000bb6:	600b      	str	r3, [r1, #0]
20000bb8:	42a8      	cmp	r0, r5
20000bba:	dbfb      	blt.n	0x20000bb4
20000bbc:	4297      	cmp	r7, r2
20000bbe:	d33c      	bcc.n	0x20000c3a
20000bc0:	2310      	movs	r3, #16
20000bc2:	6023      	str	r3, [r4, #0]
20000bc4:	f1be 0f00 	cmp.w	lr, #0
20000bc8:	d105      	bne.n	0x20000bd6
20000bca:	2301      	movs	r3, #1
20000bcc:	6023      	str	r3, [r4, #0]
20000bce:	6863      	ldr	r3, [r4, #4]
20000bd0:	f043 033c 	orr.w	r3, r3, #60	; 0x3c
20000bd4:	6063      	str	r3, [r4, #4]
20000bd6:	4638      	mov	r0, r7
20000bd8:	e8bd 83f8 	ldmia.w	sp!, {r3, r4, r5, r6, r7, r8, r9, pc}
20000bdc:	f1bc 0f01 	cmp.w	ip, #1
20000be0:	f893 0025 	ldrb.w	r0, [r3, #37]	; 0x25
20000be4:	f893 3023 	ldrb.w	r3, [r3, #35]	; 0x23
20000be8:	d112      	bne.n	0x20000c10
20000bea:	7623      	strb	r3, [r4, #24]
20000bec:	b128      	cbz	r0, 0x20000bfa
20000bee:	2304      	movs	r3, #4
20000bf0:	6023      	str	r3, [r4, #0]
20000bf2:	6863      	ldr	r3, [r4, #4]
20000bf4:	f023 030c 	bic.w	r3, r3, #12
20000bf8:	6063      	str	r3, [r4, #4]
20000bfa:	ba2d      	rev	r5, r5
20000bfc:	61a5      	str	r5, [r4, #24]
20000bfe:	2800      	cmp	r0, #0
20000c00:	d1c3      	bne.n	0x20000b8a
20000c02:	2304      	movs	r3, #4
20000c04:	6023      	str	r3, [r4, #0]
20000c06:	6863      	ldr	r3, [r4, #4]
20000c08:	f023 030c 	bic.w	r3, r3, #12
20000c0c:	6063      	str	r3, [r4, #4]
20000c0e:	e7bc      	b.n	0x20000b8a
20000c10:	b168      	cbz	r0, 0x20000c2e
20000c12:	7623      	strb	r3, [r4, #24]
20000c14:	2304      	movs	r3, #4
20000c16:	6023      	str	r3, [r4, #0]
20000c18:	6863      	ldr	r3, [r4, #4]
20000c1a:	f023 030c 	bic.w	r3, r3, #12
20000c1e:	6063      	str	r3, [r4, #4]
20000c20:	f3c5 4307 	ubfx	r3, r5, #16, #8
20000c24:	7623      	strb	r3, [r4, #24]
20000c26:	ba6d      	rev16	r5, r5
20000c28:	b2ad      	uxth	r5, r5
20000c2a:	8325      	strh	r5, [r4, #24]
20000c2c:	e7ad      	b.n	0x20000b8a
20000c2e:	ba2d      	rev	r5, r5
20000c30:	f025 05ff 	bic.w	r5, r5, #255	; 0xff
20000c34:	431d      	orrs	r5, r3
20000c36:	61a5      	str	r5, [r4, #24]
20000c38:	e7e3      	b.n	0x20000c02
20000c3a:	5df3      	ldrb	r3, [r6, r7]
20000c3c:	3701      	adds	r7, #1
20000c3e:	7623      	strb	r3, [r4, #24]
20000c40:	e7bc      	b.n	0x20000bbc
20000c42:	bf00      	nop
20000c44:	4ae8      	ldr	r2, [pc, #928]	; (0x20000fe8)
20000c46:	2000      	movs	r0, #0
20000c48:	f1b0 7f00 	cmp.w	r0, #33554432	; 0x2000000
20000c4c:	b570      	push	{r4, r5, r6, lr}
20000c4e:	bf34      	ite	cc
20000c50:	f04f 5460 	movcc.w	r4, #939524096	; 0x38000000
20000c54:	f04f 5450 	movcs.w	r4, #872415232	; 0x34000000
20000c58:	f114 4648 	adds.w	r6, r4, #3355443200	; 0xc8000000
20000c5c:	bf18      	it	ne
20000c5e:	2601      	movne	r6, #1
20000c60:	f1b0 7f00 	cmp.w	r0, #33554432	; 0x2000000
20000c64:	4605      	mov	r5, r0
20000c66:	bf28      	it	cs
20000c68:	f100 457e 	addcs.w	r5, r0, #4261412864	; 0xfe000000
20000c6c:	4620      	mov	r0, r4
20000c6e:	f7ff fd03 	bl	0x20000678
20000c72:	4b0c      	ldr	r3, [pc, #48]	; (0x20000ca4)
20000c74:	ba2d      	rev	r5, r5
20000c76:	eb03 1386 	add.w	r3, r3, r6, lsl #6
20000c7a:	7c5a      	ldrb	r2, [r3, #17]
20000c7c:	2a01      	cmp	r2, #1
20000c7e:	f04f 0208 	mov.w	r2, #8
20000c82:	6022      	str	r2, [r4, #0]
20000c84:	f893 3020 	ldrb.w	r3, [r3, #32]
20000c88:	bf16      	itet	ne
20000c8a:	f025 05ff 	bicne.w	r5, r5, #255	; 0xff
20000c8e:	7623      	strbeq	r3, [r4, #24]
20000c90:	431d      	orrne	r5, r3
20000c92:	2310      	movs	r3, #16
20000c94:	61a5      	str	r5, [r4, #24]
20000c96:	6023      	str	r3, [r4, #0]
20000c98:	4620      	mov	r0, r4
20000c9a:	f7ff fcaf 	bl	0x200005fc
20000c9e:	2800      	cmp	r0, #0
20000ca0:	d1fa      	bne.n	0x20000c98
20000ca2:	bd70      	pop	{r4, r5, r6, pc}
20000ca4:	4ae8      	ldr	r2, [pc, #928]	; (0x20001048)
20000ca6:	2000      	movs	r0, #0
20000ca8:	23ab      	movs	r3, #171	; 0xab
20000caa:	b537      	push	{r0, r1, r2, r4, r5, lr}
20000cac:	2101      	movs	r1, #1
20000cae:	4604      	mov	r4, r0
20000cb0:	f88d 3003 	strb.w	r3, [sp, #3]
20000cb4:	f7ff fcc6 	bl	0x20000644
20000cb8:	2100      	movs	r1, #0
20000cba:	f7ff fcc3 	bl	0x20000644
20000cbe:	2304      	movs	r3, #4
20000cc0:	6003      	str	r3, [r0, #0]
20000cc2:	6843      	ldr	r3, [r0, #4]
20000cc4:	a902      	add	r1, sp, #8
20000cc6:	f023 030c 	bic.w	r3, r3, #12
20000cca:	6043      	str	r3, [r0, #4]
20000ccc:	f649 1366 	movw	r3, #39270	; 0x9966
20000cd0:	2201      	movs	r2, #1
20000cd2:	f821 3d04 	strh.w	r3, [r1, #-4]!
20000cd6:	f7ff fc17 	bl	0x20000508
20000cda:	f10d 0105 	add.w	r1, sp, #5
20000cde:	2201      	movs	r2, #1
20000ce0:	f7ff fc12 	bl	0x20000508
20000ce4:	2501      	movs	r5, #1
20000ce6:	6005      	str	r5, [r0, #0]
20000ce8:	6843      	ldr	r3, [r0, #4]
20000cea:	f043 033c 	orr.w	r3, r3, #60	; 0x3c
20000cee:	6043      	str	r3, [r0, #4]
20000cf0:	201e      	movs	r0, #30
20000cf2:	f000 fbb1 	bl	0x20001458
20000cf6:	462a      	mov	r2, r5
20000cf8:	f10d 0103 	add.w	r1, sp, #3
20000cfc:	4620      	mov	r0, r4
20000cfe:	f7ff fc03 	bl	0x20000508
20000d02:	201e      	movs	r0, #30
20000d04:	f000 fba8 	bl	0x20001458
20000d08:	b003      	add	sp, #12
20000d0a:	bd30      	pop	{r4, r5, pc}
20000d0c:	e92d 41ff 	stmdb	sp!, {r0, r1, r2, r3, r4, r5, r6, r7, r8, lr}
20000d10:	4604      	mov	r4, r0
20000d12:	461d      	mov	r5, r3
20000d14:	239f      	movs	r3, #159	; 0x9f
20000d16:	f04f 0803 	mov.w	r8, #3
20000d1a:	460f      	mov	r7, r1
20000d1c:	2100      	movs	r1, #0
20000d1e:	4616      	mov	r6, r2
20000d20:	9303      	str	r3, [sp, #12]
20000d22:	f000 fcfb 	bl	0x2000171c
20000d26:	4620      	mov	r0, r4
20000d28:	f7ff ffbe 	bl	0x20000ca8
20000d2c:	ab02      	add	r3, sp, #8
20000d2e:	f8cd 8000 	str.w	r8, [sp]
20000d32:	2201      	movs	r2, #1
20000d34:	a903      	add	r1, sp, #12
20000d36:	4620      	mov	r0, r4
20000d38:	f7ff fc01 	bl	0x2000053e
20000d3c:	f89d 3008 	ldrb.w	r3, [sp, #8]
20000d40:	3b01      	subs	r3, #1
20000d42:	b2db      	uxtb	r3, r3
20000d44:	2bfd      	cmp	r3, #253	; 0xfd
20000d46:	d90c      	bls.n	0x20000d62
20000d48:	ab02      	add	r3, sp, #8
20000d4a:	f8cd 8000 	str.w	r8, [sp]
20000d4e:	2204      	movs	r2, #4
20000d50:	a903      	add	r1, sp, #12
20000d52:	f7ff fbf4 	bl	0x2000053e
20000d56:	f89d 3008 	ldrb.w	r3, [sp, #8]
20000d5a:	3b01      	subs	r3, #1
20000d5c:	b2db      	uxtb	r3, r3
20000d5e:	2bfd      	cmp	r3, #253	; 0xfd
20000d60:	d81c      	bhi.n	0x20000d9c
20000d62:	f89d 0008 	ldrb.w	r0, [sp, #8]
20000d66:	f89d 1009 	ldrb.w	r1, [sp, #9]
20000d6a:	f89d 200a 	ldrb.w	r2, [sp, #10]
20000d6e:	7038      	strb	r0, [r7, #0]
20000d70:	7031      	strb	r1, [r6, #0]
20000d72:	702a      	strb	r2, [r5, #0]
20000d74:	2501      	movs	r5, #1
20000d76:	4b0a      	ldr	r3, [pc, #40]	; (0x20000da0)
20000d78:	f1b4 5f60 	cmp.w	r4, #939524096	; 0x38000000
20000d7c:	bf0b      	itete	eq
20000d7e:	7018      	strbeq	r0, [r3, #0]
20000d80:	70d8      	strbne	r0, [r3, #3]
20000d82:	7059      	strbeq	r1, [r3, #1]
20000d84:	7119      	strbne	r1, [r3, #4]
20000d86:	bf0c      	ite	eq
20000d88:	709a      	strbeq	r2, [r3, #2]
20000d8a:	715a      	strbne	r2, [r3, #5]
20000d8c:	4620      	mov	r0, r4
20000d8e:	2101      	movs	r1, #1
20000d90:	f000 fcc4 	bl	0x2000171c
20000d94:	4628      	mov	r0, r5
20000d96:	b004      	add	sp, #16
20000d98:	e8bd 81f0 	ldmia.w	sp!, {r4, r5, r6, r7, r8, pc}
20000d9c:	2500      	movs	r5, #0
20000d9e:	e7f5      	b.n	0x20000d8c
20000da0:	0258      	lsls	r0, r3, #9
20000da2:	2000      	movs	r0, #0
20000da4:	e92d 43f0 	stmdb	sp!, {r4, r5, r6, r7, r8, r9, lr}
20000da8:	f110 4748 	adds.w	r7, r0, #3355443200	; 0xc8000000
20000dac:	bf18      	it	ne
20000dae:	2701      	movne	r7, #1
20000db0:	4e6e      	ldr	r6, [pc, #440]	; (0x20000f6c)
20000db2:	b08b      	sub	sp, #44	; 0x2c
20000db4:	19f3      	adds	r3, r6, r7
20000db6:	f893 3080 	ldrb.w	r3, [r3, #128]	; 0x80
20000dba:	2b00      	cmp	r3, #0
20000dbc:	f000 80d3 	beq.w	0x20000f66
20000dc0:	f04f 0900 	mov.w	r9, #0
20000dc4:	01bf      	lsls	r7, r7, #6
20000dc6:	19f5      	adds	r5, r6, r7
20000dc8:	7dab      	ldrb	r3, [r5, #22]
20000dca:	f88d 9000 	strb.w	r9, [sp]
20000dce:	2b00      	cmp	r3, #0
20000dd0:	7ceb      	ldrb	r3, [r5, #19]
20000dd2:	bf18      	it	ne
20000dd4:	f04f 0802 	movne.w	r8, #2
20000dd8:	f88d 3001 	strb.w	r3, [sp, #1]
20000ddc:	7cab      	ldrb	r3, [r5, #18]
20000dde:	bf08      	it	eq
20000de0:	f04f 0800 	moveq.w	r8, #0
20000de4:	f88d 3002 	strb.w	r3, [sp, #2]
20000de8:	68eb      	ldr	r3, [r5, #12]
20000dea:	4604      	mov	r4, r0
20000dec:	4798      	blx	r3
20000dee:	f895 1026 	ldrb.w	r1, [r5, #38]	; 0x26
20000df2:	2302      	movs	r3, #2
20000df4:	f88d 1009 	strb.w	r1, [sp, #9]
20000df8:	f895 1027 	ldrb.w	r1, [r5, #39]	; 0x27
20000dfc:	2201      	movs	r2, #1
20000dfe:	f88d 100c 	strb.w	r1, [sp, #12]
20000e02:	f895 1028 	ldrb.w	r1, [r5, #40]	; 0x28
20000e06:	f88d 3005 	strb.w	r3, [sp, #5]
20000e0a:	f88d 100d 	strb.w	r1, [sp, #13]
20000e0e:	2114      	movs	r1, #20
20000e10:	f88d 100e 	strb.w	r1, [sp, #14]
20000e14:	f895 1020 	ldrb.w	r1, [r5, #32]
20000e18:	f88d 3006 	strb.w	r3, [sp, #6]
20000e1c:	f88d 1011 	strb.w	r1, [sp, #17]
20000e20:	f240 510f 	movw	r1, #1295	; 0x50f
20000e24:	f8ad 1014 	strh.w	r1, [sp, #20]
20000e28:	2106      	movs	r1, #6
20000e2a:	f88d 1017 	strb.w	r1, [sp, #23]
20000e2e:	f895 1021 	ldrb.w	r1, [r5, #33]	; 0x21
20000e32:	f88d 3007 	strb.w	r3, [sp, #7]
20000e36:	f88d 101e 	strb.w	r1, [sp, #30]
20000e3a:	f895 1022 	ldrb.w	r1, [r5, #34]	; 0x22
20000e3e:	f88d 2008 	strb.w	r2, [sp, #8]
20000e42:	f88d 1020 	strb.w	r1, [sp, #32]
20000e46:	2107      	movs	r1, #7
20000e48:	f88d 2010 	strb.w	r2, [sp, #16]
20000e4c:	f88d 2016 	strb.w	r2, [sp, #22]
20000e50:	f88d 201d 	strb.w	r2, [sp, #29]
20000e54:	f88d 0003 	strb.w	r0, [sp, #3]
20000e58:	f88d 8004 	strb.w	r8, [sp, #4]
20000e5c:	f88d 800a 	strb.w	r8, [sp, #10]
20000e60:	f88d 800b 	strb.w	r8, [sp, #11]
20000e64:	f88d 900f 	strb.w	r9, [sp, #15]
20000e68:	f88d 8012 	strb.w	r8, [sp, #18]
20000e6c:	f88d 8013 	strb.w	r8, [sp, #19]
20000e70:	f88d 8018 	strb.w	r8, [sp, #24]
20000e74:	f88d 801f 	strb.w	r8, [sp, #31]
20000e78:	f88d 8021 	strb.w	r8, [sp, #33]	; 0x21
20000e7c:	f88d 1022 	strb.w	r1, [sp, #34]	; 0x22
20000e80:	f88d 2023 	strb.w	r2, [sp, #35]	; 0x23
20000e84:	2238      	movs	r2, #56	; 0x38
20000e86:	f88d 3026 	strb.w	r3, [sp, #38]	; 0x26
20000e8a:	f88d 3027 	strb.w	r3, [sp, #39]	; 0x27
20000e8e:	7deb      	ldrb	r3, [r5, #23]
20000e90:	f88d 2024 	strb.w	r2, [sp, #36]	; 0x24
20000e94:	f88d 8025 	strb.w	r8, [sp, #37]	; 0x25
20000e98:	f88d 9019 	strb.w	r9, [sp, #25]
20000e9c:	b963      	cbnz	r3, 0x20000eb8
20000e9e:	4669      	mov	r1, sp
20000ea0:	4620      	mov	r0, r4
20000ea2:	f000 fd57 	bl	0x20001954
20000ea6:	7c2b      	ldrb	r3, [r5, #16]
20000ea8:	045b      	lsls	r3, r3, #17
20000eaa:	f403 3300 	and.w	r3, r3, #131072	; 0x20000
20000eae:	ea6f 4353 	mvn.w	r3, r3, lsr #17
20000eb2:	ea6f 4343 	mvn.w	r3, r3, lsl #17
20000eb6:	6323      	str	r3, [r4, #48]	; 0x30
20000eb8:	2301      	movs	r3, #1
20000eba:	4669      	mov	r1, sp
20000ebc:	4620      	mov	r0, r4
20000ebe:	19f5      	adds	r5, r6, r7
20000ec0:	f88d 3000 	strb.w	r3, [sp]
20000ec4:	f000 fd46 	bl	0x20001954
20000ec8:	7deb      	ldrb	r3, [r5, #23]
20000eca:	b35b      	cbz	r3, 0x20000f24
20000ecc:	4669      	mov	r1, sp
20000ece:	f04f 5050 	mov.w	r0, #872415232	; 0x34000000
20000ed2:	f000 fd3f 	bl	0x20001954
20000ed6:	f04f 5350 	mov.w	r3, #872415232	; 0x34000000
20000eda:	685a      	ldr	r2, [r3, #4]
20000edc:	f442 4280 	orr.w	r2, r2, #16384	; 0x4000
20000ee0:	605a      	str	r2, [r3, #4]
20000ee2:	685a      	ldr	r2, [r3, #4]
20000ee4:	f422 4200 	bic.w	r2, r2, #32768	; 0x8000
20000ee8:	605a      	str	r2, [r3, #4]
20000eea:	f895 203c 	ldrb.w	r2, [r5, #60]	; 0x3c
20000eee:	b16a      	cbz	r2, 0x20000f0c
20000ef0:	6c5a      	ldr	r2, [r3, #68]	; 0x44
20000ef2:	f042 0208 	orr.w	r2, r2, #8
20000ef6:	645a      	str	r2, [r3, #68]	; 0x44
20000ef8:	6c5a      	ldr	r2, [r3, #68]	; 0x44
20000efa:	f895 103b 	ldrb.w	r1, [r5, #59]	; 0x3b
20000efe:	f422 527f 	bic.w	r2, r2, #16320	; 0x3fc0
20000f02:	f022 0230 	bic.w	r2, r2, #48	; 0x30
20000f06:	ea42 1201 	orr.w	r2, r2, r1, lsl #4
20000f0a:	645a      	str	r2, [r3, #68]	; 0x44
20000f0c:	f04f 5150 	mov.w	r1, #872415232	; 0x34000000
20000f10:	19f3      	adds	r3, r6, r7
20000f12:	6c4a      	ldr	r2, [r1, #68]	; 0x44
20000f14:	f893 303a 	ldrb.w	r3, [r3, #58]	; 0x3a
20000f18:	f022 0207 	bic.w	r2, r2, #7
20000f1c:	f003 0307 	and.w	r3, r3, #7
20000f20:	4313      	orrs	r3, r2
20000f22:	644b      	str	r3, [r1, #68]	; 0x44
20000f24:	68e3      	ldr	r3, [r4, #12]
20000f26:	443e      	add	r6, r7
20000f28:	f023 5343 	bic.w	r3, r3, #817889280	; 0x30c00000
20000f2c:	7d72      	ldrb	r2, [r6, #21]
20000f2e:	f423 137c 	bic.w	r3, r3, #4128768	; 0x3f0000
20000f32:	f043 5300 	orr.w	r3, r3, #536870912	; 0x20000000
20000f36:	ea43 4302 	orr.w	r3, r3, r2, lsl #16
20000f3a:	7c72      	ldrb	r2, [r6, #17]
20000f3c:	60e3      	str	r3, [r4, #12]
20000f3e:	2a01      	cmp	r2, #1
20000f40:	bf0c      	ite	eq
20000f42:	f44f 5200 	moveq.w	r2, #8192	; 0x2000
20000f46:	2200      	movne	r2, #0
20000f48:	6923      	ldr	r3, [r4, #16]
20000f4a:	f023 030c 	bic.w	r3, r3, #12
20000f4e:	f043 0304 	orr.w	r3, r3, #4
20000f52:	6123      	str	r3, [r4, #16]
20000f54:	6863      	ldr	r3, [r4, #4]
20000f56:	f423 5300 	bic.w	r3, r3, #8192	; 0x2000
20000f5a:	4313      	orrs	r3, r2
20000f5c:	6063      	str	r3, [r4, #4]
20000f5e:	6923      	ldr	r3, [r4, #16]
20000f60:	f423 43e0 	bic.w	r3, r3, #28672	; 0x7000
20000f64:	6123      	str	r3, [r4, #16]
20000f66:	b00b      	add	sp, #44	; 0x2c
20000f68:	e8bd 83f0 	ldmia.w	sp!, {r4, r5, r6, r7, r8, r9, pc}
20000f6c:	4ae8      	ldr	r2, [pc, #928]	; (0x20001310)
20000f6e:	2000      	movs	r0, #0
20000f70:	6842      	ldr	r2, [r0, #4]
20000f72:	f110 4348 	adds.w	r3, r0, #3355443200	; 0xc8000000
20000f76:	f022 0201 	bic.w	r2, r2, #1
20000f7a:	6042      	str	r2, [r0, #4]
20000f7c:	f04f 0201 	mov.w	r2, #1
20000f80:	bf18      	it	ne
20000f82:	2301      	movne	r3, #1
20000f84:	6002      	str	r2, [r0, #0]
20000f86:	6842      	ldr	r2, [r0, #4]
20000f88:	f042 023c 	orr.w	r2, r2, #60	; 0x3c
20000f8c:	6042      	str	r2, [r0, #4]
20000f8e:	4a04      	ldr	r2, [pc, #16]	; (0x20000fa0)
20000f90:	eb02 1383 	add.w	r3, r2, r3, lsl #6
20000f94:	7c9a      	ldrb	r2, [r3, #18]
20000f96:	b112      	cbz	r2, 0x20000f9e
20000f98:	7c19      	ldrb	r1, [r3, #16]
20000f9a:	f7ff bb53 	b.w	0x20000644
20000f9e:	4770      	bx	lr
20000fa0:	4ae8      	ldr	r2, [pc, #928]	; (0x20001344)
20000fa2:	2000      	movs	r0, #0
20000fa4:	b510      	push	{r4, lr}
20000fa6:	4c1b      	ldr	r4, [pc, #108]	; (0x20001014)
20000fa8:	f894 3080 	ldrb.w	r3, [r4, #128]	; 0x80
20000fac:	b16b      	cbz	r3, 0x20000fca
20000fae:	7de3      	ldrb	r3, [r4, #23]
20000fb0:	b95b      	cbnz	r3, 0x20000fca
20000fb2:	f04f 5060 	mov.w	r0, #939524096	; 0x38000000
20000fb6:	f7ff ffdb 	bl	0x20000f70
20000fba:	f04f 5360 	mov.w	r3, #939524096	; 0x38000000
20000fbe:	2208      	movs	r2, #8
20000fc0:	601a      	str	r2, [r3, #0]
20000fc2:	22b9      	movs	r2, #185	; 0xb9
20000fc4:	761a      	strb	r2, [r3, #24]
20000fc6:	2210      	movs	r2, #16
20000fc8:	601a      	str	r2, [r3, #0]
20000fca:	f894 3081 	ldrb.w	r3, [r4, #129]	; 0x81
20000fce:	b173      	cbz	r3, 0x20000fee
20000fd0:	f894 3057 	ldrb.w	r3, [r4, #87]	; 0x57
20000fd4:	b95b      	cbnz	r3, 0x20000fee
20000fd6:	f04f 5050 	mov.w	r0, #872415232	; 0x34000000
20000fda:	f7ff ffc9 	bl	0x20000f70
20000fde:	f04f 5350 	mov.w	r3, #872415232	; 0x34000000
20000fe2:	2208      	movs	r2, #8
20000fe4:	601a      	str	r2, [r3, #0]
20000fe6:	22b9      	movs	r2, #185	; 0xb9
20000fe8:	761a      	strb	r2, [r3, #24]
20000fea:	2210      	movs	r2, #16
20000fec:	601a      	str	r2, [r3, #0]
20000fee:	f04f 43a0 	mov.w	r3, #1342177280	; 0x50000000
20000ff2:	6a5a      	ldr	r2, [r3, #36]	; 0x24
20000ff4:	06d2      	lsls	r2, r2, #27
20000ff6:	d40b      	bmi.n	0x20001010
20000ff8:	f3ef 8010 	mrs	r0, PRIMASK
20000ffc:	f04f 0101 	mov.w	r1, #1
20001000:	f381 8810 	msr	PRIMASK, r1
20001004:	681a      	ldr	r2, [r3, #0]
20001006:	f422 5280 	bic.w	r2, r2, #4096	; 0x1000
2000100a:	601a      	str	r2, [r3, #0]
2000100c:	f380 8810 	msr	PRIMASK, r0
20001010:	bd10      	pop	{r4, pc}
20001012:	bf00      	nop
20001014:	4ae8      	ldr	r2, [pc, #928]	; (0x200013b8)
20001016:	2000      	movs	r0, #0
20001018:	b508      	push	{r3, lr}
2000101a:	f7ff fa5d 	bl	0x200004d8
2000101e:	2304      	movs	r3, #4
20001020:	6003      	str	r3, [r0, #0]
20001022:	6843      	ldr	r3, [r0, #4]
20001024:	f023 030c 	bic.w	r3, r3, #12
20001028:	6043      	str	r3, [r0, #4]
2000102a:	6843      	ldr	r3, [r0, #4]
2000102c:	f043 0301 	orr.w	r3, r3, #1
20001030:	6043      	str	r3, [r0, #4]
20001032:	bd08      	pop	{r3, pc}
20001034:	e92d 4ff7 	stmdb	sp!, {r0, r1, r2, r4, r5, r6, r7, r8, r9, sl, fp, lr}
20001038:	f3ef 8a10 	mrs	sl, PRIMASK
2000103c:	f04f 0101 	mov.w	r1, #1
20001040:	f381 8810 	msr	PRIMASK, r1
20001044:	f04f 43a0 	mov.w	r3, #1342177280	; 0x50000000
20001048:	6a5a      	ldr	r2, [r3, #36]	; 0x24
2000104a:	06d2      	lsls	r2, r2, #27
2000104c:	d40b      	bmi.n	0x20001066
2000104e:	f3ef 8010 	mrs	r0, PRIMASK
20001052:	f04f 0101 	mov.w	r1, #1
20001056:	f381 8810 	msr	PRIMASK, r1
2000105a:	681a      	ldr	r2, [r3, #0]
2000105c:	f442 5280 	orr.w	r2, r2, #4096	; 0x1000
20001060:	601a      	str	r2, [r3, #0]
20001062:	f380 8810 	msr	PRIMASK, r0
20001066:	4d37      	ldr	r5, [pc, #220]	; (0x20001144)
20001068:	f895 3082 	ldrb.w	r3, [r5, #130]	; 0x82
2000106c:	b113      	cbz	r3, 0x20001074
2000106e:	f895 3057 	ldrb.w	r3, [r5, #87]	; 0x57
20001072:	b92b      	cbnz	r3, 0x20001080
20001074:	f7ff fcae 	bl	0x200009d4
20001078:	f04f 5050 	mov.w	r0, #872415232	; 0x34000000
2000107c:	f7ff fe92 	bl	0x20000da4
20001080:	2700      	movs	r7, #0
20001082:	f8df b0c4 	ldr.w	fp, [pc, #196]	; 0x20001148
20001086:	f8df 80c4 	ldr.w	r8, [pc, #196]	; 0x2000114c
2000108a:	f8df 90c4 	ldr.w	r9, [pc, #196]	; 0x20001150
2000108e:	f817 300b 	ldrb.w	r3, [r7, fp]
20001092:	2f00      	cmp	r7, #0
20001094:	bf0c      	ite	eq
20001096:	f04f 5460 	moveq.w	r4, #939524096	; 0x38000000
2000109a:	f04f 5450 	movne.w	r4, #872415232	; 0x34000000
2000109e:	b14b      	cbz	r3, 0x200010b4
200010a0:	eb05 1387 	add.w	r3, r5, r7, lsl #6
200010a4:	7ddb      	ldrb	r3, [r3, #23]
200010a6:	b16b      	cbz	r3, 0x200010c4
200010a8:	f895 3082 	ldrb.w	r3, [r5, #130]	; 0x82
200010ac:	b913      	cbnz	r3, 0x200010b4
200010ae:	4620      	mov	r0, r4
200010b0:	f7ff ffb2 	bl	0x20001018
200010b4:	b127      	cbz	r7, 0x200010c0
200010b6:	f38a 8810 	msr	PRIMASK, sl
200010ba:	b003      	add	sp, #12
200010bc:	e8bd 8ff0 	ldmia.w	sp!, {r4, r5, r6, r7, r8, r9, sl, fp, pc}
200010c0:	2701      	movs	r7, #1
200010c2:	e7e4      	b.n	0x2000108e
200010c4:	f114 4648 	adds.w	r6, r4, #3355443200	; 0xc8000000
200010c8:	bf18      	it	ne
200010ca:	2601      	movne	r6, #1
200010cc:	01b6      	lsls	r6, r6, #6
200010ce:	19ab      	adds	r3, r5, r6
200010d0:	8e98      	ldrh	r0, [r3, #52]	; 0x34
200010d2:	f000 f9c1 	bl	0x20001458
200010d6:	2201      	movs	r2, #1
200010d8:	6863      	ldr	r3, [r4, #4]
200010da:	f023 0301 	bic.w	r3, r3, #1
200010de:	6063      	str	r3, [r4, #4]
200010e0:	6022      	str	r2, [r4, #0]
200010e2:	6863      	ldr	r3, [r4, #4]
200010e4:	f043 033c 	orr.w	r3, r3, #60	; 0x3c
200010e8:	6063      	str	r3, [r4, #4]
200010ea:	f898 3000 	ldrb.w	r3, [r8]
200010ee:	2bef      	cmp	r3, #239	; 0xef
200010f0:	d119      	bne.n	0x20001126
200010f2:	f898 3001 	ldrb.w	r3, [r8, #1]
200010f6:	2b80      	cmp	r3, #128	; 0x80
200010f8:	d115      	bne.n	0x20001126
200010fa:	f898 3002 	ldrb.w	r3, [r8, #2]
200010fe:	2b18      	cmp	r3, #24
20001100:	d111      	bne.n	0x20001126
20001102:	2108      	movs	r1, #8
20001104:	2366      	movs	r3, #102	; 0x66
20001106:	6021      	str	r1, [r4, #0]
20001108:	7623      	strb	r3, [r4, #24]
2000110a:	2310      	movs	r3, #16
2000110c:	6023      	str	r3, [r4, #0]
2000110e:	6021      	str	r1, [r4, #0]
20001110:	2199      	movs	r1, #153	; 0x99
20001112:	2032      	movs	r0, #50	; 0x32
20001114:	7621      	strb	r1, [r4, #24]
20001116:	6023      	str	r3, [r4, #0]
20001118:	9201      	str	r2, [sp, #4]
2000111a:	f000 f99d 	bl	0x20001458
2000111e:	9a01      	ldr	r2, [sp, #4]
20001120:	f889 2000 	strb.w	r2, [r9]
20001124:	e7c3      	b.n	0x200010ae
20001126:	2308      	movs	r3, #8
20001128:	6023      	str	r3, [r4, #0]
2000112a:	23ab      	movs	r3, #171	; 0xab
2000112c:	7623      	strb	r3, [r4, #24]
2000112e:	2310      	movs	r3, #16
20001130:	442e      	add	r6, r5
20001132:	6023      	str	r3, [r4, #0]
20001134:	8ef0      	ldrh	r0, [r6, #54]	; 0x36
20001136:	f000 f98f 	bl	0x20001458
2000113a:	2300      	movs	r3, #0
2000113c:	f889 3000 	strb.w	r3, [r9]
20001140:	e7b5      	b.n	0x200010ae
20001142:	bf00      	nop
20001144:	4ae8      	ldr	r2, [pc, #928]	; (0x200014e8)
20001146:	2000      	movs	r0, #0
20001148:	4b68      	ldr	r3, [pc, #416]	; (0x200012ec)
2000114a:	2000      	movs	r0, #0
2000114c:	0258      	lsls	r0, r3, #9
2000114e:	2000      	movs	r0, #0
20001150:	d1c8      	bne.n	0x200010e4
20001152:	2005      	movs	r0, #5
20001154:	b538      	push	{r3, r4, r5, lr}
20001156:	4604      	mov	r4, r0
20001158:	f3ef 8510 	mrs	r5, PRIMASK
2000115c:	f04f 0101 	mov.w	r1, #1
20001160:	f381 8810 	msr	PRIMASK, r1
20001164:	f7ff ff04 	bl	0x20000f70
20001168:	f7ff fa9a 	bl	0x200006a0
2000116c:	4601      	mov	r1, r0
2000116e:	4620      	mov	r0, r4
20001170:	f7ff ff52 	bl	0x20001018
20001174:	f385 8810 	msr	PRIMASK, r5
20001178:	f081 0001 	eor.w	r0, r1, #1
2000117c:	b2c0      	uxtb	r0, r0
2000117e:	bd38      	pop	{r3, r4, r5, pc}
20001180:	e92d 47f0 	stmdb	sp!, {r4, r5, r6, r7, r8, r9, sl, lr}
20001184:	4680      	mov	r8, r0
20001186:	460e      	mov	r6, r1
20001188:	4617      	mov	r7, r2
2000118a:	469a      	mov	sl, r3
2000118c:	f3ef 8910 	mrs	r9, PRIMASK
20001190:	f04f 0101 	mov.w	r1, #1
20001194:	f381 8810 	msr	PRIMASK, r1
20001198:	f7ff feea 	bl	0x20000f70
2000119c:	4b18      	ldr	r3, [pc, #96]	; (0x20001200)
2000119e:	781c      	ldrb	r4, [r3, #0]
200011a0:	b1ac      	cbz	r4, 0x200011ce
200011a2:	f1ba 0f0f 	cmp.w	sl, #15
200011a6:	d928      	bls.n	0x200011fa
200011a8:	f006 050f 	and.w	r5, r6, #15
200011ac:	f1c5 0510 	rsb	r5, r5, #16
200011b0:	462a      	mov	r2, r5
200011b2:	4639      	mov	r1, r7
200011b4:	4630      	mov	r0, r6
200011b6:	f7ff fcab 	bl	0x20000b10
200011ba:	4604      	mov	r4, r0
200011bc:	4640      	mov	r0, r8
200011be:	f7ff fa1d 	bl	0x200005fc
200011c2:	2800      	cmp	r0, #0
200011c4:	d1fa      	bne.n	0x200011bc
200011c6:	ebaa 0a05 	sub.w	sl, sl, r5
200011ca:	442f      	add	r7, r5
200011cc:	442e      	add	r6, r5
200011ce:	f1ba 0f00 	cmp.w	sl, #0
200011d2:	d00a      	beq.n	0x200011ea
200011d4:	4652      	mov	r2, sl
200011d6:	4639      	mov	r1, r7
200011d8:	4630      	mov	r0, r6
200011da:	f7ff fc99 	bl	0x20000b10
200011de:	4404      	add	r4, r0
200011e0:	4640      	mov	r0, r8
200011e2:	f7ff fa0b 	bl	0x200005fc
200011e6:	2800      	cmp	r0, #0
200011e8:	d1fa      	bne.n	0x200011e0
200011ea:	4640      	mov	r0, r8
200011ec:	f7ff ff14 	bl	0x20001018
200011f0:	f389 8810 	msr	PRIMASK, r9
200011f4:	4620      	mov	r0, r4
200011f6:	e8bd 87f0 	ldmia.w	sp!, {r4, r5, r6, r7, r8, r9, sl, pc}
200011fa:	2400      	movs	r4, #0
200011fc:	e7e7      	b.n	0x200011ce
200011fe:	bf00      	nop
20001200:	d1c8      	bne.n	0x20001194
20001202:	2005      	movs	r0, #5
20001204:	f1b0 7f00 	cmp.w	r0, #33554432	; 0x2000000
20001208:	b570      	push	{r4, r5, r6, lr}
2000120a:	4605      	mov	r5, r0
2000120c:	bf2c      	ite	cs
2000120e:	f04f 5450 	movcs.w	r4, #872415232	; 0x34000000
20001212:	f04f 5460 	movcc.w	r4, #939524096	; 0x38000000
20001216:	f3ef 8610 	mrs	r6, PRIMASK
2000121a:	f04f 0101 	mov.w	r1, #1
2000121e:	f381 8810 	msr	PRIMASK, r1
20001222:	6863      	ldr	r3, [r4, #4]
20001224:	f114 4248 	adds.w	r2, r4, #3355443200	; 0xc8000000
20001228:	f023 0301 	bic.w	r3, r3, #1
2000122c:	6063      	str	r3, [r4, #4]
2000122e:	f04f 0301 	mov.w	r3, #1
20001232:	bf18      	it	ne
20001234:	2201      	movne	r2, #1
20001236:	6023      	str	r3, [r4, #0]
20001238:	6863      	ldr	r3, [r4, #4]
2000123a:	4620      	mov	r0, r4
2000123c:	f043 033c 	orr.w	r3, r3, #60	; 0x3c
20001240:	6063      	str	r3, [r4, #4]
20001242:	4b08      	ldr	r3, [pc, #32]	; (0x20001264)
20001244:	eb03 1382 	add.w	r3, r3, r2, lsl #6
20001248:	7c19      	ldrb	r1, [r3, #16]
2000124a:	f7ff f9fb 	bl	0x20000644
2000124e:	f7ff f943 	bl	0x200004d8
20001252:	4628      	mov	r0, r5
20001254:	f7ff fcf8 	bl	0x20000c48
20001258:	4620      	mov	r0, r4
2000125a:	f7ff fedd 	bl	0x20001018
2000125e:	f386 8810 	msr	PRIMASK, r6
20001262:	bd70      	pop	{r4, r5, r6, pc}
20001264:	4ae8      	ldr	r2, [pc, #928]	; (0x20001608)
20001266:	2000      	movs	r0, #0
20001268:	e92d 47f3 	stmdb	sp!, {r0, r1, r4, r5, r6, r7, r8, r9, sl, lr}
2000126c:	f001 ff98 	bl	0x200031a0
20001270:	4b71      	ldr	r3, [pc, #452]	; (0x20001438)
20001272:	f04f 42a0 	mov.w	r2, #1342177280	; 0x50000000
20001276:	6a1b      	ldr	r3, [r3, #32]
20001278:	f3c3 0308 	ubfx	r3, r3, #0, #9
2000127c:	b103      	cbz	r3, 0x20001280
2000127e:	6a53      	ldr	r3, [r2, #36]	; 0x24
20001280:	6953      	ldr	r3, [r2, #20]
20001282:	f04f 5660 	mov.w	r6, #939524096	; 0x38000000
20001286:	f413 4f00 	tst.w	r3, #32768	; 0x8000
2000128a:	f04f 43a0 	mov.w	r3, #1342177280	; 0x50000000
2000128e:	bf14      	ite	ne
20001290:	f44f 6260 	movne.w	r2, #3584	; 0xe00
20001294:	f44f 6280 	moveq.w	r2, #1024	; 0x400
20001298:	2500      	movs	r5, #0
2000129a:	2701      	movs	r7, #1
2000129c:	f04f 0802 	mov.w	r8, #2
200012a0:	f8d3 30f0 	ldr.w	r3, [r3, #240]	; 0xf0
200012a4:	6873      	ldr	r3, [r6, #4]
200012a6:	4c65      	ldr	r4, [pc, #404]	; (0x2000143c)
200012a8:	f423 6360 	bic.w	r3, r3, #3584	; 0xe00
200012ac:	4313      	orrs	r3, r2
200012ae:	6073      	str	r3, [r6, #4]
200012b0:	6873      	ldr	r3, [r6, #4]
200012b2:	f8df 918c 	ldr.w	r9, [pc, #396]	; 0x20001440
200012b6:	f443 7380 	orr.w	r3, r3, #256	; 0x100
200012ba:	6073      	str	r3, [r6, #4]
200012bc:	f7ff fb8a 	bl	0x200009d4
200012c0:	2101      	movs	r1, #1
200012c2:	f04f 5050 	mov.w	r0, #872415232	; 0x34000000
200012c6:	f000 fa29 	bl	0x2000171c
200012ca:	f88d 5005 	strb.w	r5, [sp, #5]
200012ce:	f88d 7004 	strb.w	r7, [sp, #4]
200012d2:	ab02      	add	r3, sp, #8
200012d4:	442b      	add	r3, r5
200012d6:	f813 3c04 	ldrb.w	r3, [r3, #-4]
200012da:	b373      	cbz	r3, 0x2000133a
200012dc:	f10d 0302 	add.w	r3, sp, #2
200012e0:	f10d 0201 	add.w	r2, sp, #1
200012e4:	f10d 0103 	add.w	r1, sp, #3
200012e8:	4630      	mov	r0, r6
200012ea:	f7ff fd0f 	bl	0x20000d0c
200012ee:	1963      	adds	r3, r4, r5
200012f0:	f883 0080 	strb.w	r0, [r3, #128]	; 0x80
200012f4:	2800      	cmp	r0, #0
200012f6:	d043      	beq.n	0x20001380
200012f8:	2200      	movs	r2, #0
200012fa:	f89d 1003 	ldrb.w	r1, [sp, #3]
200012fe:	f89d 0001 	ldrb.w	r0, [sp, #1]
20001302:	f89d c002 	ldrb.w	ip, [sp, #2]
20001306:	f8df e13c 	ldr.w	lr, [pc, #316]	; 0x20001444
2000130a:	f85e 3022 	ldr.w	r3, [lr, r2, lsl #2]
2000130e:	f893 a000 	ldrb.w	sl, [r3]
20001312:	458a      	cmp	sl, r1
20001314:	d107      	bne.n	0x20001326
20001316:	f893 a001 	ldrb.w	sl, [r3, #1]
2000131a:	4582      	cmp	sl, r0
2000131c:	d103      	bne.n	0x20001326
2000131e:	f893 a002 	ldrb.w	sl, [r3, #2]
20001322:	45e2      	cmp	sl, ip
20001324:	d00f      	beq.n	0x20001346
20001326:	3201      	adds	r2, #1
20001328:	2a0c      	cmp	r2, #12
2000132a:	d1ee      	bne.n	0x2000130a
2000132c:	2300      	movs	r3, #0
2000132e:	1962      	adds	r2, r4, r5
20001330:	f882 3080 	strb.w	r3, [r2, #128]	; 0x80
20001334:	e007      	b.n	0x20001346
20001336:	46a8      	mov	r8, r5
20001338:	e7cb      	b.n	0x200012d2
2000133a:	f1b6 5f60 	cmp.w	r6, #939524096	; 0x38000000
2000133e:	d142      	bne.n	0x200013c6
20001340:	1962      	adds	r2, r4, r5
20001342:	f882 7080 	strb.w	r7, [r2, #128]	; 0x80
20001346:	1962      	adds	r2, r4, r5
20001348:	f892 2080 	ldrb.w	r2, [r2, #128]	; 0x80
2000134c:	b1c2      	cbz	r2, 0x20001380
2000134e:	eb04 1c85 	add.w	ip, r4, r5, lsl #6
20001352:	f103 0e40 	add.w	lr, r3, #64	; 0x40
20001356:	4662      	mov	r2, ip
20001358:	6818      	ldr	r0, [r3, #0]
2000135a:	6859      	ldr	r1, [r3, #4]
2000135c:	3308      	adds	r3, #8
2000135e:	c203      	stmia	r2!, {r0, r1}
20001360:	4573      	cmp	r3, lr
20001362:	4694      	mov	ip, r2
20001364:	d1f7      	bne.n	0x20001356
20001366:	4630      	mov	r0, r6
20001368:	eb04 1585 	add.w	r5, r4, r5, lsl #6
2000136c:	f7ff fe00 	bl	0x20000f70
20001370:	686b      	ldr	r3, [r5, #4]
20001372:	4798      	blx	r3
20001374:	4630      	mov	r0, r6
20001376:	f7ff fd15 	bl	0x20000da4
2000137a:	4630      	mov	r0, r6
2000137c:	f7ff fe4c 	bl	0x20001018
20001380:	2501      	movs	r5, #1
20001382:	45a8      	cmp	r8, r5
20001384:	f04f 5650 	mov.w	r6, #872415232	; 0x34000000
20001388:	d1d5      	bne.n	0x20001336
2000138a:	f04f 43a0 	mov.w	r3, #1342177280	; 0x50000000
2000138e:	6a59      	ldr	r1, [r3, #36]	; 0x24
20001390:	f894 2080 	ldrb.w	r2, [r4, #128]	; 0x80
20001394:	06c9      	lsls	r1, r1, #27
20001396:	d424      	bmi.n	0x200013e2
20001398:	2a00      	cmp	r2, #0
2000139a:	d03f      	beq.n	0x2000141c
2000139c:	f894 3081 	ldrb.w	r3, [r4, #129]	; 0x81
200013a0:	b96b      	cbnz	r3, 0x200013be
200013a2:	f3ef 8010 	mrs	r0, PRIMASK
200013a6:	f04f 0101 	mov.w	r1, #1
200013aa:	f381 8810 	msr	PRIMASK, r1
200013ae:	f04f 42a0 	mov.w	r2, #1342177280	; 0x50000000
200013b2:	6813      	ldr	r3, [r2, #0]
200013b4:	f423 4300 	bic.w	r3, r3, #32768	; 0x8000
200013b8:	6013      	str	r3, [r2, #0]
200013ba:	f380 8810 	msr	PRIMASK, r0
200013be:	2001      	movs	r0, #1
200013c0:	b002      	add	sp, #8
200013c2:	e8bd 87f0 	ldmia.w	sp!, {r4, r5, r6, r7, r8, r9, sl, pc}
200013c6:	1963      	adds	r3, r4, r5
200013c8:	f883 7080 	strb.w	r7, [r3, #128]	; 0x80
200013cc:	f10d 0201 	add.w	r2, sp, #1
200013d0:	f10d 0302 	add.w	r3, sp, #2
200013d4:	f10d 0103 	add.w	r1, sp, #3
200013d8:	4630      	mov	r0, r6
200013da:	f7ff fc97 	bl	0x20000d0c
200013de:	464b      	mov	r3, r9
200013e0:	e7b1      	b.n	0x20001346
200013e2:	b1da      	cbz	r2, 0x2000141c
200013e4:	2200      	movs	r2, #0
200013e6:	f894 3030 	ldrb.w	r3, [r4, #48]	; 0x30
200013ea:	6ae0      	ldr	r0, [r4, #44]	; 0x2c
200013ec:	089b      	lsrs	r3, r3, #2
200013ee:	f102 6160 	add.w	r1, r2, #234881024	; 0xe000000
200013f2:	3110      	adds	r1, #16
200013f4:	429a      	cmp	r2, r3
200013f6:	ea4f 0181 	mov.w	r1, r1, lsl #2
200013fa:	d30a      	bcc.n	0x20001412
200013fc:	2100      	movs	r1, #0
200013fe:	009a      	lsls	r2, r3, #2
