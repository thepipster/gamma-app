
import qwiic_micropressure
import sys
import time

def runExample():
	print("\nQwiic MicroPressure Example 1 - Basic Readings\n")

	myMicroPressure = qwiic_micropressure.QwiicMicroPressure()

	if myMicroPressure.is_connected() == False:
		print("The device isn't connected to the system. Please check your connection", \
			file=sys.stderr)
		return

	myMicroPressure.begin()

	while True:

		print("Pressure(PSI): ", myMicroPressure.read_pressure())
		print("Pressure(Pa): ", myMicroPressure.read_pressure(myMicroPressure.kPressurePa))
		print("Pressure(kPa): ", myMicroPressure.read_pressure(myMicroPressure.kPressureKpa))
		print("Pressure(Torr): ", myMicroPressure.read_pressure(myMicroPressure.kPressureTorr))
		print("Pressure(InHg): ", myMicroPressure.read_pressure(myMicroPressure.kPressureInHg))
		print("Pressure(Atm): ", myMicroPressure.read_pressure(myMicroPressure.kPressureAtm))
		print("Pressure(Bar): ", myMicroPressure.read_pressure(myMicroPressure.kPressureBar))

		time.sleep(0.500)

if __name__ == '__main__':
	try:
		runExample()
	except (KeyboardInterrupt, SystemExit) as exErr:
		print("\nEnding Example 1")
		sys.exit(0)